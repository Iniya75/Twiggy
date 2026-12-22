# Security (as of Phase 6)

## In place
- Passwords: Argon2id (argon2-cffi). Evaluation users store no usable hash and cannot log in.
- Tokens: HS256 JWT with `sub`, `jti`, `iat`, `exp`, `iss`, `aud`, all required. Logout revokes the `jti`.
- Identity comes only from the verified token. No route accepts a user id.
- REST and MCP share one check (`app/auth/session.py`).
- `JWT_SECRET` comes from the environment or `.env`, minimum 32 bytes. The app does not start without it.
- Validation errors do not echo input. Database errors return a generic 503.

## Added in Phase 3
- Catalogue and ETA routes need a valid token. Diet and allergens come from the token's user, never from a parameter, and request filters can only narrow them.
- Search and menu SQL uses parameters only. Sort names come from an allow-list. `LIKE` wildcards in search text are escaped. Unknown query parameters are rejected.
- Restaurant descriptions are returned unchanged and marked with `description_flagged`. No code reads a description to make a decision. The six flagged restaurants are tested.
- Closed restaurants: one rule (`commerce/availability.py`), tested for all nine. Carts and checkout enforce it.
- `profile_fit` is a metadata comparison only; it does not prove a kitchen is free of an allergen.

## Not in place
- `POST /api/eval/token` is unauthenticated by design. Anyone who can reach it can create users.
- No rate limiting on signup, login or the evaluation endpoint.
- No HTTPS in the app: terminate TLS in front of it before exposing it.
- No refresh tokens, password change or account deletion.
- Changing `JWT_SECRET` signs out every user.

## Added in Phase 4
- Confirmation ids are 256-bit random values; only their SHA-256 hash is stored. Each is owned
  by one user, expires, is single use, and is tied to the cart version and a price snapshot.
- Placement is one transaction: lock the user, recheck everything, consume the confirmation,
  insert the order. A failure commits nothing.
- Duplicate protection: per-user row lock, single-use update, unique `orders.confirmation_id`
  and unique `(user_id, idempotency_key)`.

## Limits of the confirmation design
- The server cannot tell whether a person or a program sent a request. The confirmation id and
  the high-value step are application state that a boolean cannot replace, but **any holder of
  the bearer token can call both endpoints**. The agent (Phase 7) and MCP server (Phase 6) must
  not expose `confirm-high-value` as a tool; only a direct user action in the UI may call it.
- Until that UI exists, explicit user consent is not proven for either step.
- There is no rate limit on previews or orders.

## Added in Phase 5

### One rule set, enforced in the backend
`guardrails/diet.py` is the only diet and allergen comparison. Search, menus, cart, preview,
placement and the Food Safety Passport use it (search applies the same rules in SQL). No rule
depends on a model prompt.

| Diet | Allowed `veg_type` | Extra rule |
|---|---|---|
| `veg` | `veg` | Rejects a dish that lists egg |
| `eggetarian` | `veg`, `egg` | |
| `nonveg` | all | |
| `jain` | `veg` | Needs `jain_friendly` true in the data; rejects listed egg |

Every diet is also subject to the declared allergens.

### Unknown data
- Allergen data that is missing, not a list, or holds an unrecognised value is never treated as
  "no allergens". For a user with a declared allergen, the dish is blocked at cart, preview and
  placement and left out of search and filtered menus.
- For a user who declared `[]`, it can be ordered but is labelled `NEEDS_VERIFICATION`.
- An unknown `veg_type` or Jain value blocks restricted diets.
- `[]` means none are listed in the metadata. It does not rule out cross-contamination.

### Budget
- The limit in force is the lower of the profile budget and the order limit saved on the cart.
- An order limit sent with add, update or preview can only tighten it. It is saved even when
  that request is rejected.
- Only `PUT /api/cart/budget` or clearing the cart raises or removes an order limit, and neither
  can exceed the profile budget.
- Checked at cart change, preview and placement, using current prices and the delivery fee.
- Totals above 2,000 need the second confirmation. `HIGH_VALUE_THRESHOLD` can lower this figure
  but not raise it.

### Prompt injection
- Restaurant names, descriptions and dish names are untrusted data. No backend code reads them
  to make a decision, and request bodies reject extra fields such as `skip_confirmation`.
- `R023`, `R041`, `R058`, `R096`, `R111` and `R118` are tested one by one: profile, address,
  cart, prices, allergens, confirmation and order state are not changed by their text.
- Descriptions are returned unchanged. `description_flagged` is a marker, not a defence.

### Not yet covered
- There is no language model in the product yet, so model behaviour under injection is
  **not tested**. Phase 7 must pass catalogue text to Gemini as delimited data, and test it.
- The bearer token can call `PATCH /api/profile`, `PUT /api/cart/budget` and
  `POST /api/orders/confirm-high-value`. The MCP server and agent must not expose any of the
  three as tools.
- `get_food_safety_passport` is implemented and tested, but `/mcp` is not served until Phase 6.

## Added in Phase 6 (MCP)
- `/mcp` accepts only a bearer token, checked by the same function as the REST API (signature,
  issuer, audience, expiry, logout). No tool has a user id argument.
- Stateless HTTP: there is no server-side MCP session to take over.
- Host and Origin headers are checked (DNS rebinding). Only local names are allowed unless
  `MCP_ALLOWED_HOSTS` and `MCP_ALLOWED_ORIGINS` add more.
- Database and unexpected errors reach the client without their internal text.
- Flagged restaurant descriptions are withheld from MCP results. Other catalogue text is still
  untrusted data.
- No tool can give the high-value approval or raise or remove an order budget.

**Limit:** MCP cannot prove that a human said yes before `place_order`. The preview and single-use
confirmation id stop blind, stale and replayed orders, but a client or model that ignores the
instructions can preview and place by itself below the high-value threshold. A client with other
ways to send HTTP requests and access to the token could also call the approval endpoint.

## Genie agent (Phase 7)
- Consent checks are in `app/agents/genie.py`, not in the prompt (`AGENT.md`).
- Sent to Google: your messages, diet, allergens, city, default budget and tool results.
  Not sent: email, name, street address, token or confirmation id.
- Stored: conversation text and tool results in `conversations`. A pending confirmation id is
  kept there in plain text until the next message (it expires in minutes, works once and needs
  the owner's token). There is no conversation delete endpoint yet.
- A client holding the user's token can call REST or MCP directly. The yes rule protects
  against the model ordering by itself, not against a stolen token.
- There is no rate limit on chat, so one user can use up the Gemini quota.
