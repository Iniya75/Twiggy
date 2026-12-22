# Twiggy Genie: Progress

| Phase | Status |
|---|---|
| 0 Audit | Dataset inspected. Local workspace audit not received. |
| 1 Database and import | Code complete, verified in Claude's sandbox. **Waiting for your local verification.** |
| 2 Authentication and profiles | PASSED in Claude's sandbox. Not yet run on your machine. `/mcp` itself is Phase 6. |
| 3 Commerce API (catalogue, menus, ETA) | PASSED in Claude's sandbox. Not yet run on your machine. |
| 4 Cart, checkout, simulator | PASSED in Claude's sandbox. Not yet run on your machine. |
| 5 Guardrails and Food Safety Passport | PASSED in Claude's sandbox. Not yet run on your machine. |
| 6-12 | NOT STARTED |

## Files created
- Root: `README.md`, `.env.example`, `.gitignore`, `.gitattributes`, `docker-compose.yml`, `.github/copilot-instructions.md`
- `data/official/` (six files, unchanged)
- `backend/`: `requirements.txt`, `pytest.ini`, `app/config.py`, `app/database/`, `app/scripts/`, `tests/`
- `docs/`: plan, progress, schema, import guide, `reports/sandbox_import_report.json`
- `scripts/`: audit script and its tests

## Tests executed (Claude sandbox: Linux, Python 3.12.3, MySQL 8.0.46)
| Test | Result |
|---|---|
| `pytest` in `backend/` | 17 passed |
| `pytest scripts/tests` | 4 passed |
| Migrate, import, re-import, CSV re-import, verify-only | imported, skipped_unchanged, skipped_unchanged, verified |
| SELECT check | 120 restaurants, 3000 dishes, 40 intents, 111 open, six flagged ids |
| Your machine | not run |
| Docker Compose / MySQL 8.4 / Windows | not run |

## Known problems
- README and data disagree on the spice range (1-5 vs 0-5).
- Mandatory requirements document not provided.

## Remaining work
- You: run the README steps and share the output.
- Then Phases 2 to 12.

## Phase 2: authentication and profiles

Phase 1 local verification is still outstanding; Phase 2 was started at your request.

### Files
- New: `backend/app/{main.py,api,auth,services,repositories,schemas,guardrails}`, `app/database/migrations/004_auth.sql`, `tests/test_auth.py`, `tests/test_mcp_bearer.py`, `backend/pyproject.toml`, `docs/SECURITY.md`
- Changed: `app/config.py`, `requirements.txt`, `tests/test_database.py` (4 migrations), `.env.example`, `README.md`, `docs/DATABASE_SCHEMA.md`

### Run (Linux, Python 3.12.3, MySQL 8.0.46, clean virtual environment)
| Command or check | Result |
|---|---|
| `python -m pytest` in `backend/` | 70 passed |
| `python -m pytest scripts/tests` | 4 passed |
| Upgrade a Phase 1 database with imported data | 004 applied; `--verify-only`: verified |
| Live `uvicorn`: eval token, profile, readyz | 200; no token in the server log |
| Token from `/api/eval/token` against MCP SDK 2.3.0 bearer middleware, Streamable HTTP | accepted; missing, invalid and logged-out tokens rejected |
| Windows, Docker Compose, MySQL 8.4 | not run |

The MCP check uses a test server with one probe tool. The product `/mcp` server and its eight tools are not implemented.

### Decisions to confirm
- `budget` may be omitted from `/api/eval/token` (39 of 40 official intents have none). Explicit `null` is rejected.
- Any non-blank city is accepted. `Madurai` is not one of the six dataset cities, so it has no restaurants.
- Unknown allergens are rejected, because they could not be enforced.

### Next phase prerequisites
- Phase 3 needs a delivery destination per city (evaluation users have no address or coordinates).
- Registered users have no coordinates yet.


## Phase 3: Twiggy Commerce API (catalogue, menus, ETA)

Numbering follows `CLAUDE.md` section 18. Phase 3 was built on the Phase 2 zip you uploaded; Phases 1 and 2 were first re-run unchanged (70 + 4 tests passed, 120 restaurants / 111 open / 3000 dishes verified).

### Implemented
- `GET /api/restaurants` (filters: city, cuisine, vegetarian, jain, min rating, max dish price, spice range, max ETA, availability, text search; sorting; pagination), `GET /api/restaurants/{id}`, `GET /api/restaurants/{id}/menu`, `POST /api/eta/estimate`. Pydantic request and response models. All need a bearer token.
- Profile diet and allergens are applied as hard constraints; request filters can only narrow them.
- ETA = prep + Haversine travel at `TRAVEL_SPEED_KMPH` (default 20). City-centre fallback for the six cities, labelled `city_fallback`, `is_real_address: false`. See `docs/ETA.md`.
- Closed-restaurant rule in `app/commerce/availability.py` (`require_orderable`, optional row lock). Not yet called by a cart; carts are Phase 4.
- Migration `005_catalog_indexes.sql` (two indexes; `EXPLAIN` shows them used as covering indexes).

### Files
- New: `app/eta/{calculator,destinations}.py`, `app/commerce/availability.py`, `app/guardrails/diet.py`, `app/repositories/{catalog,search_text}.py`, `app/schemas/catalog.py`, `app/services/{catalog,eta}.py`, `app/api/{restaurants,eta}.py`, `migrations/005_catalog_indexes.sql`, `tests/{test_catalog,test_eta,test_availability}.py`, `docs/{ETA,API_REFERENCE}.md`
- Changed: `app/config.py` (EtaSettings), `app/main.py`, `app/api/dependencies.py`, `app/repositories/profiles.py` (one added function), `tests/conftest.py` (module-scoped `catalog_db` fixture), `tests/test_database.py` and `tests/test_auth.py` (migration count 4 -> 5), `.env.example`, `README.md`, `docs/{DATABASE_SCHEMA,SECURITY,IMPLEMENTATION_PLAN}.md`

### Run (Linux, Python 3.13.18, MySQL 8.0.46, clean virtual environment)
| Command or check | Result |
|---|---|
| `python -m pytest` in `backend/` | 175 passed, 0 skipped (70 earlier + 105 new) |
| `python -m pytest scripts/tests` | 4 passed |
| `ruff check app tests` | 1 finding, in the Phase 1 `tests/conftest.py` (blind `except Exception`), left as it was |
| Live `uvicorn`: eval token, filtered search, no token, misspelt filter | 200 / 401 / 422 as expected; token not in server log |
| Mutation check (spice_max truthiness, inverted allergen filter, exclusive rating bound) | each made a test fail |
| Windows, Docker Compose, MySQL 8.4 | not run |

New tests compare the API with an independent oracle over `data/official/*.json`: all 6 cities, all 8 cuisines, rating / price / spice (including 0) boundaries, combined filters, text search, SQL-injection text, diet and each of the 7 allergens, ETA, sorting, pagination (no duplicates), all 120 menus (3,000 dishes) against the source, the nine closed restaurants, the six flagged descriptions.

### Decisions to confirm
- **Availability** is the dataset's `is_open`. `open_hours` is returned but not used (12 restaurants run `18:00-02:00`, and tests must not depend on the clock). Closed restaurants stay in search results with `orderable: false`; use `is_open=true` to hide them.
- **Menu dishes have no description**: the official dishes have no such field, so none is returned.
- **City** defaults to the profile city when `city` is not sent.
- **Restaurant ETA** in search uses the fastest dish that passes the filters.
- A user whose profile has no diet or allergens gets no filtering for that part and `profile_fit: unverified`.
- Straight-line ETA to a restaurant in another city is computed, not refused. Phase 4 should decide.

### Limitations
- Search loads the matching restaurants (at most 120 here) and sorts, filters by ETA and pages in Python, so ETA logic exists once.
- Registered users still cannot save coordinates, so they also use the city fallback.
- Not yet in `docker-compose.yml`: the backend service (later phase).

### Next phase prerequisites
- Phase 4 needs an `accepted` order status (current enum lacks it), a delivery-fee rule, and `require_orderable` wired into cart add, preview and placement.

## Phase 4: cart, checkout and order lifecycle

Before changing anything, Phase 3 was re-run unchanged: 175 + 4 tests passed.

### Implemented
- Authenticated cart, preview, high-value confirmation, atomic placement with idempotency,
  order history, tracking, cancellation and a separate status worker. Migration 006.
- Approved defaults: separate high-value endpoint; orders over budget blocked; cancel only in
  PLACED/ACCEPTED; delivery fee configurable (default 0); no orders outside the profile city;
  diet and allergens must be declared; city-centre fallback address for users without one.
- Fixed: interrupted migrations 004/005 could not be resumed; `.gitignore` excluded
  `docs/reports/`.

### Files
- New: `app/{api/cart,api/orders,services/pricing,services/cart,services/checkout,services/orders}.py`,
  `app/repositories/{carts,orders}.py`, `app/schemas/commerce.py`, `app/commerce/errors.py`,
  `app/simulator/`, `migrations/006_checkout.sql`, `tests/test_checkout.py`, `ARCHITECTURE.md`,
  `CLAUDE.md` (your copy)
- Changed: `app/{main,config}.py`, `app/api/dependencies.py`, `app/scripts/migrate.py`,
  `tests/{test_database,test_auth}.py` (migration 006), `.env.example`, `.gitignore`, `README.md`,
  `docs/{API_REFERENCE,SECURITY,DATABASE_SCHEMA,PROGRESS}.md`

### Run (Linux, Python 3.12.3, MySQL 8.0.46)
| Command or check | Result |
|---|---|
| `python -m pytest` in `backend/` | 234 passed (175 earlier + 3 migration resume + 56 checkout) |
| Checkout tests, 5 repeated runs | 56 passed each time |
| `python -m pytest scripts/tests` | 4 passed |
| Phase 3 database upgrade, then `--verify-only` | 006 applied; verified |
| Live API and worker | Order went PLACED to DELIVERED; no token in the API log |
| Deliberately disabling 9 protections, one at a time | 8 made tests fail. The confirmation row lock did not: the user lock already covers it |
| `ruff check app tests` | 1 finding, the existing one in `tests/conftest.py` |
| `ruff format --check app tests` | Clean |
| Windows, Docker, MySQL 8.4 | Not run |

### Not implemented or limited
- Endpoint possession is not proof of a human's consent: see `SECURITY.md`.
- `GET /api/orders/{id}/events` (live stream) is Phase 10; history is in the order response.
- The worker and API are not in `docker-compose.yml` (release phase).
- No payment records.

### Next phase prerequisites
- Phase 5 builds the Food Safety Passport on `guardrails/` and `services/pricing.py`.

## Phase 5: guardrails and Food Safety Passport

Before changing anything, Phase 4 was re-run unchanged: 234 + 4 tests passed. Inspection:
`docs/reports/phase4_inspection.md`.

### Implemented
- Diet, allergen, Jain and unknown-data rules in one place; budget at cart, preview and
  placement; `POST /api/food-safety/passport`; tool `get_food_safety_passport`.
- Fixed: unusable allergen data caused a server error in the cart and could appear in an
  allergic user's search; `HIGH_VALUE_THRESHOLD` could be raised above 2,000.

### Behaviour changes
- Menus are filtered by the profile by default (`compatible_only=false` lists everything).
- Adding or increasing a cart item above the budget is now refused.
- A budget sent with add, update or preview stays on the cart.

### Files
- New: `app/safety/`, `app/mcp_server/`, `app/guardrails/budget.py`,
  `app/{api,services,schemas}/food_safety.py`, `migrations/007_cart_budget.sql`,
  `tests/{test_guardrails,test_food_safety,test_mcp_food_safety}.py`,
  `docs/reports/phase4_inspection.md`
- Changed: `app/{main,config}.py`, `app/api/cart.py`, `app/guardrails/{allergens,diet}.py`,
  `app/repositories/{carts,catalog}.py`, `app/schemas/{catalog,commerce}.py`,
  `app/services/{cart,catalog,checkout,pricing}.py`,
  `tests/{conftest,test_auth,test_catalog,test_checkout,test_database}.py` (migration 007,
  menu default, cart budget, one lint comment), `README.md`, `ARCHITECTURE.md`,
  `docs/{SECURITY,API_REFERENCE,DATABASE_SCHEMA,PROGRESS}.md`

### Run (Linux, Python 3.12.3, MySQL 8.0.46)
| Command or check | Result |
|---|---|
| `python -m pytest` in `backend/` | 319 passed, three runs in a row |
| `python -m pytest scripts/tests` | 4 passed |
| `ruff check app tests` | Clean |
| `ruff format --check app tests ../scripts` | Clean |
| Upgrade of a Phase 4 database, then `--verify-only` | 007 applied; verified |
| Live `uvicorn`: eval token, passport, no token | 200 / 200 / 401; token not in the log |
| 11 protections disabled one at a time | All 11 made a test fail |
| Windows, Docker Compose, MySQL 8.4, MCP Inspector | Not run |

### Not implemented or limited
- `/mcp` is not served; the eight required tools are Phase 6.
- No Gemini integration, so model-level prompt injection is not tested.
- The dataset has no ingredient lists or kitchen data.

### Next phase prerequisites
- Phase 6 calls `app.mcp_server.food_safety.register` on the product server, and must not expose
  profile update, order-budget change or high-value confirmation as tools.

