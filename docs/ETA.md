# Delivery ETA (Phase 3)

`ETA = preparation time + travel time`, in whole minutes. Code: `backend/app/eta/`.
One function (`estimate_eta`) is used by restaurant search, restaurant detail, menus and
`POST /api/eta/estimate`.

## Formula
1. **Distance**: Haversine (great-circle) distance in km between the restaurant's `lat`/`lng`
   and the delivery point. Earth radius 6371.0088 km.
2. **Travel minutes** = `ceil(distance_km / speed_kmph * 60)`. The value is rounded to 6 decimals
   before `ceil`, so floating-point noise cannot add a minute.
3. **Prep minutes**: the dish's `prep_minutes` from the dataset, chosen as below.
4. **Total** = prep + travel. `distance_km` is shown rounded to 2 decimals.

## Configuration
| Variable | Default | Meaning |
|---|---|---|
| `TRAVEL_SPEED_KMPH` | `20` | Average courier speed. Must be above 0 and at most 120. |

## Which prep time is used
| Where | `prep_basis` | Rule |
|---|---|---|
| Menu dish | `dish` | That dish's own prep time |
| Restaurant in search | `fastest_matching_dish` | Fastest dish that passes the active dish filters |
| Restaurant detail | `fastest_menu_dish` | Fastest dish on the menu (a lower bound) |
| `POST /api/eta/estimate` with `dish_ids` | `slowest_listed_dish` | Slowest listed dish (assumes the kitchen cooks in parallel) |
| `POST /api/eta/estimate` without `dish_ids` | `fastest_menu_dish` | Lower bound |

`max_eta` and `sort=eta_asc` use the restaurant-level value.

## Delivery destination
Order of preference: coordinates in the request (`dest_lat`/`dest_lng`, or `destination` in the
POST body) > saved profile coordinates > **city-centre fallback**. Every response says which one
was used (`destination.source`) and whether it is a real address (`is_real_address`).

Evaluation-token users have only a city. For them the fallback is used. It is **not** their
address. The six fallback points are the mean latitude/longitude of that city's restaurants in
the official data, rounded to 5 decimals (`backend/app/eta/destinations.py`):

| City | Latitude | Longitude |
|---|---|---|
| Bengaluru | 12.96801 | 77.58710 |
| Mumbai | 19.05897 | 72.87822 |
| Delhi | 28.62248 | 77.21457 |
| Hyderabad | 17.38923 | 78.48036 |
| Chennai | 13.06893 | 80.27467 |
| Pune | 18.51159 | 73.87447 |

`tests/test_eta.py` recomputes these from `data/official/restaurants.json`. A city outside this
list has no fallback; ETA is then `null`, and a filter that needs it (`max_eta`, `sort=eta_asc`)
returns 422 asking for a location.

## What the estimate is not
- Straight-line distance understates road distance. No road network is used.
- No live traffic, GPS, weather, courier availability or historical delivery data.
- No confidence level yet (Phase 9, Delivery ETA Confidence Engine).
- A restaurant in a different city from the destination gets a (very long) computed ETA. Phase 4
  must decide whether to refuse such orders.
