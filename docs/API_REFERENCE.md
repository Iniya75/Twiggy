# API reference (Phases 3 to 5)

All routes below need `Authorization: Bearer <token>` (401 otherwise). Interactive docs:
`/docs`. Auth, profile and health routes are in `README.md`.

Prices are the official whole-rupee values (`343`, not `343.0`). `allergens: []` means none are
listed in the data; it does not guarantee a kitchen is free of cross-contact.

## GET /api/restaurants
Restaurants that have at least one dish passing the dish filters. Unknown query parameters are
rejected (422).

| Parameter | Type | Meaning |
|---|---|---|
| `q` | text, 1-100 | Contains-match on restaurant name, or on a dish name that also passes the dish filters. Case-insensitive; `%` and `_` are literal. |
| `city` | text | Exact, case-insensitive. Default: the profile city. |
| `cuisine` | text | Exact, case-insensitive |
| `min_rating` | 0-5 | Restaurant rating, inclusive |
| `is_open` | bool | `true` open only, `false` closed only, omitted both |
| `vegetarian` | bool | `true`: only `veg` dishes count. `false` adds nothing. |
| `jain_friendly` | bool | `true`: only dishes with `jain_friendly` count |
| `max_price` | number > 0 | Dish price at or below this |
| `spice_min`, `spice_max` | 0-5 | Dish spice level range (0 is a real level) |
| `max_eta` | minutes | Restaurant ETA at or below this (needs a destination) |
| `dest_lat`, `dest_lng` | numbers | Delivery point; send both or neither |
| `sort` | `rating_desc` (default), `eta_asc`, `name_asc`, `price_asc` | Ties broken by id |
| `page`, `page_size` | 1.., 1-100 (default 20) | Pagination |

**Profile is a hard constraint.** The signed-in user's diet and allergens are always applied to
which dishes count (veg: `veg`; eggetarian: `veg`, `egg`; jain: `veg` and `jain_friendly`;
nonveg: all; any allergen in the profile removes dishes listing it). Request filters can only
narrow this. If the profile has no diet or no allergens declared, that part cannot be applied;
`applied.profile_declared` is `false`.

Response: `items[]`, `page`, `page_size`, `total`, `total_pages`, `applied` (effective city and
profile constraints), `destination`. Each item has the official restaurant fields,
`description_flagged` (see SECURITY.md), `orderable`, `matching_dishes`, `min_matching_price`
and `eta`.

## GET /api/restaurants/{restaurant_id}
Official fields plus `dish_count`, prep and price ranges, `eta` (fastest menu dish) and
`destination`. Optional `dest_lat`/`dest_lng`. 404 if unknown, 422 if the id is not `R###`.

## GET /api/restaurants/{restaurant_id}/menu
Official dish fields: `id`, `restaurant_id`, `name`, `veg_type`, `jain_friendly`,
`spice_level`, `allergens`, `price`, `prep_minutes`, `rating`. The dataset has no dish
description, so none is returned. Added per dish: `eta` and `profile_fit`
(`compatible`, `incompatible` with `reasons`, or `unverified` when the profile or the dish data
is incomplete).

Parameters: `vegetarian`, `jain_friendly`, `max_price`, `spice_min`, `spice_max`,
`compatible_only` (default `true`: the profile filters the menu; `false` lists every dish), `dest_lat`/`dest_lng`,
`sort` (`id` default, `price_asc`, `price_desc`, `rating_desc`, `name_asc`), `page`,
`page_size`. Also returns `orderable`.

## POST /api/eta/estimate
```json
{"restaurant_id": "R001", "dish_ids": ["D0001"], "destination": {"lat": 12.97, "lng": 77.59}}
```
`dish_ids` and `destination` are optional. Returns `eta`, `destination`, `orderable` and
`assumptions`. 404 unknown restaurant; 422 for dishes not on that menu or no destination.
See `docs/ETA.md`.

## Availability
`orderable` is `is_open` from the dataset. Closed restaurants stay visible. `open_hours` is
information only. Phase 4 must call `commerce.availability.require_orderable` on cart changes,
preview and placement (with `lock=True` inside the placement transaction).

# Cart and orders (Phase 4)

All routes need a Bearer token. Requests carry ids and quantities only; prices come from MySQL
and unknown fields are rejected. A guessed id belonging to another user returns 404.

## Cart
| Route | Body | Notes |
|---|---|---|
| `GET /api/cart` | | Current prices, fee, total, ETA, and `issues` that would block checkout |
| `POST /api/cart/items` | `{"dish_id":"D0001","quantity":1,"budget":400}` | Adds to the line; 1-50 per dish; `budget` optional |
| `PATCH /api/cart/items/{item_id}` | `{"quantity":2}` | Sets the quantity; `item_id` is the dish id; `budget` optional |
| `PUT /api/cart/budget` | `{"budget":600}` or `{"budget":null}` | Explicitly replaces or removes the order limit |
| `DELETE /api/cart/items/{item_id}` | | Always allowed |
| `POST /api/cart/clear` | | Empties the cart |

One restaurant per cart. Adding and updating check availability, city, diet, allergens and
budget. Lowering a quantity is not refused for budget. Each cart line has a `safety_status`.

A `budget` sent with add, update or preview is saved on the cart and can only tighten the limit.
The profile budget always applies.

## Checkout
1. `POST /api/orders/preview`, optional `{"budget": 400}` (can only tighten the limit in force).
   Returns items, prices, fee, total, ETA, address, validation results, `confirmation_id`,
   `expires_at` and `requires_high_value_confirmation`. A newer preview replaces the older one.
2. Only if the total is above the threshold: `POST /api/orders/confirm-high-value` with
   `{"confirmation_id":"...","total":2058}`.
3. `POST /api/orders` with `{"confirmation_id":"..."}` returns 201. Retrying with the same
   `Idempotency-Key` (8-64 characters) returns the same order with 200.

## Orders
`PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED`, advanced by the worker every
`SIMULATOR_INTERVAL_SECONDS`. Cancellation is allowed in `PLACED` and `ACCEPTED` only.
`estimated_delivery_at` is preparation plus straight-line travel time, not live tracking.
`GET /api/orders` takes `page` and `page_size`.

## Error codes
Errors are `{"code": "...", "detail": "..."}` (authentication and input validation errors have
`detail` only).

| Status | Codes |
|---|---|
| 404 | `DISH_NOT_FOUND`, `ITEM_NOT_IN_CART`, `CONFIRMATION_NOT_FOUND`, `ORDER_NOT_FOUND`, `PROFILE_MISSING` |
| 409 | `RESTAURANT_CLOSED`, `DIFFERENT_RESTAURANT`, `CONFIRMATION_USED`, `CONFIRMATION_INVALIDATED`, `CONFIRMATION_EXPIRED`, `CONFIRMATION_STALE`, `PRICE_CHANGED`, `HIGH_VALUE_CONFIRMATION_REQUIRED`, `HIGH_VALUE_NOT_REQUIRED`, `IDEMPOTENCY_KEY_REUSED`, `NOT_CANCELLABLE`, `CONFLICT` |
| 422 | `CART_EMPTY`, `CITY_REQUIRED`, `OUTSIDE_DELIVERY_CITY`, `PROFILE_INCOMPLETE`, `NEEDS_VERIFICATION`, `DIET_CONFLICT`, `ALLERGEN_CONFLICT`, `BUDGET_EXCEEDED`, `QUANTITY_LIMIT`, `TOTAL_MISMATCH` |

# Food Safety Passport (Phase 5)

## POST /api/food-safety/passport
Bearer token required. Body: `{"dish_id": "D0001"}`. Extra fields are rejected: diet and
allergens always come from the signed-in user's profile.

Returns `dish_id`, `dish_name`, `restaurant_id`, `status`, `reasons`, `diet`, `allergens`,
`jain`, `ingredient_metadata`, `cross_contamination` and `validated_at` (UTC).

| `status` | Meaning |
|---|---|
| `REJECTED_ALLERGEN` | A listed allergen matches the profile (reported ahead of diet) |
| `REJECTED_DIET` | The dish does not fit the diet |
| `NEEDS_VERIFICATION` | Dish data or profile is incomplete |
| `PASSED_METADATA_CHECKS` | No conflict in the listed metadata; not a kitchen safety guarantee |

It does not check availability, city or budget. 404 `DISH_NOT_FOUND`.

## MCP tool `get_food_safety_passport`
Argument: `dish_id`. Same result, for the token's user. Registered by
`app.mcp_server.food_safety.register`; the application serves `/mcp` from Phase 6.

## Genie agent (Phase 7)
`POST /api/genie/chat`, `GET /api/genie/conversations`, `GET /api/genie/conversations/{id}`.
Bearer token required. Fields and errors: `AGENT.md`.

## Budget optimizer
`POST /api/budget/optimize` (Bearer): `{"budget": 500, "party_size": 3, "spice_max": 3}`.
`POST /api/eta/estimate` now also returns `confidence`, `reasons`, `window_start`, `window_end`.
