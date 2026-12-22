# Twiggy Genie

Phases 1-7 (the Genie agent has not yet been run against live Gemini, see `docs/PROGRESS.md`): MySQL database, dataset import, authentication and profiles, restaurant search, menus, delivery ETA, cart, checkout, a simulated order lifecycle, backend food-safety guardrails, a Food Safety Passport, an MCP server and the Genie chat agent. No real food is delivered and no money is charged. Run commands from the project root in PowerShell.

## 1. Python
```
python -m venv .venv
.venv\Scripts\Activate.ps1          # macOS/Linux: source .venv/bin/activate
python -m pip install -r backend/requirements.txt
Copy-Item .env.example .env         # macOS/Linux: cp .env.example .env
```
Fill in `MYSQL_PASSWORD` (and `MYSQL_ROOT_PASSWORD` for Docker) and `JWT_SECRET` in `.env`. Skip the copy if you already have `.env`, but still set `JWT_SECRET`. Generate one with:
```
python -c "import secrets;print(secrets.token_urlsafe(48))"
```
Upgrading from Phase 1: reinstall the requirements and run the migration again. Imported data is kept.

## 2a. MySQL with Docker (port 3307)
```
docker compose up -d --wait mysql
docker compose exec mysql mysql -uroot -p
```
In the MySQL prompt, allow the tests to create temporary databases:
```
GRANT ALL ON `twiggy\_genie\_test\_%`.* TO 'twiggy'@'%';
```

## 2b. Or your installed MySQL (set MYSQL_PORT=3306)
Run in Workbench as an administrator, with your own password:
```
CREATE USER 'twiggy'@'localhost' IDENTIFIED BY 'choose-a-password';
CREATE USER 'twiggy'@'127.0.0.1' IDENTIFIED BY 'choose-a-password';
GRANT ALL ON twiggy_genie.* TO 'twiggy'@'localhost';
GRANT ALL ON twiggy_genie.* TO 'twiggy'@'127.0.0.1';
GRANT ALL ON `twiggy\_genie\_test\_%`.* TO 'twiggy'@'localhost';
GRANT ALL ON `twiggy\_genie\_test\_%`.* TO 'twiggy'@'127.0.0.1';
```

## 3. Migrate, import, test
```
cd backend
python -m app.scripts.migrate
python -m app.scripts.import_dataset
python -m app.scripts.import_dataset --verify-only
python -m pytest -v
```
Expect `imported` (or `skipped_unchanged`), then `verified`, with no failures. Database tests are **skipped** if MySQL is unreachable, so check that nothing was skipped.

## 4. Run the API (from `backend/`)
```
uvicorn app.main:app --port 8000
```
Interactive docs: http://localhost:8000/docs

| Route | Auth | Purpose |
|---|---|---|
| `POST /api/auth/signup` | none | `{"email","password"}` (8-128 characters); returns a token |
| `POST /api/auth/login` | none | Returns `{"access_token","token_type","expires_in"}` |
| `POST /api/auth/logout` | Bearer | Revokes that token (204) |
| `GET /api/profile` | Bearer | Your profile |
| `PATCH /api/profile` | Bearer | Any of `full_name`, `diet`, `allergens`, `default_budget`, `city`, `address` |
| `POST /api/eval/token` | none | New evaluation user; returns `{"token"}` |
| `GET /health`, `GET /readyz` | none | Liveness; database ready |
| `GET /api/restaurants` | Bearer | Search and filter, with ETA and pagination |
| `GET /api/restaurants/{id}` | Bearer | Restaurant details |
| `GET /api/restaurants/{id}/menu` | Bearer | Original dish data with profile fit and ETA |
| `POST /api/eta/estimate` | Bearer | Prep time + travel time estimate |
| `POST /api/food-safety/passport` | Bearer | Diet and allergen assessment of one dish |

Catalogue filters, ETA assumptions and examples: `docs/API_REFERENCE.md` and `docs/ETA.md`. Optional setting: `TRAVEL_SPEED_KMPH` (default 20).

Diets: `veg`, `nonveg`, `jain`, `eggetarian`. Allergens: `dairy`, `egg`, `gluten`, `peanut`, `shellfish`, `soy`, `tree_nut` (aliases such as `peanuts` are accepted and stored as sent).

## 5. Cart, checkout and simulator
Upgrading from Phase 3: run `python -m app.scripts.migrate` once. Data is kept.

Start the status worker in a second terminal (from `backend/`), next to the API:
```
python -m app.simulator.worker
```
| Route (Bearer) | Purpose |
|---|---|
| `GET /api/cart`, `POST /api/cart/items`, `PATCH`/`DELETE /api/cart/items/{item_id}`, `POST /api/cart/clear` | Cart; `item_id` is the dish id |
| `POST /api/orders/preview` | Check the cart and get a confirmation id (5 minutes, single use) |
| `POST /api/orders/confirm-high-value` | Second approval for totals above ₹2,000 |
| `POST /api/orders` | Place the order; optional `Idempotency-Key` header |
| `GET /api/orders`, `GET /api/orders/{id}`, `POST /api/orders/{id}/cancel` | History, tracking, cancellation |

Rules and error codes: `docs/API_REFERENCE.md`.

Upgrading from Phase 4: run `python -m app.scripts.migrate` once. Data is kept.

`PUT /api/cart/budget` sets or removes the limit for the current order. A budget sent with add,
update or preview can only tighten it. See `docs/SECURITY.md`.

## Evaluation token
```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}'
```
PowerShell:
```powershell
Invoke-RestMethod -Method Post http://localhost:8000/api/eval/token -ContentType "application/json" -Body '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}'
```
The response is exactly `{"token":"..."}`. It is the bearer token for the REST API and for `/mcp`. Each call creates a new user. `budget` may be omitted.

## 6. MCP server
`uvicorn` in section 4 also serves MCP (Streamable HTTP, official SDK) at
`http://localhost:8000/mcp`, with the same bearer token as the REST API.

Tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`,
`place_order`, `track_order`, `cancel_order`, plus `update_cart_item`, `clear_cart` and
`get_food_safety_passport`.

With the server and worker running, check it with the official client (from `backend/`):
```
python -m app.scripts.mcp_check --url http://localhost:8000
```
MCP Inspector, Claude Desktop, Cursor and the tool reference: `docs/MCP_CLIENT_SETUP.md`.
Reaching `/mcp` by a public name needs `MCP_ALLOWED_HOSTS`.

## 7. Genie agent
Run `python -m pip install -r backend/requirements.txt` again (adds `google-genai`), set
`GEMINI_API_KEY` in `.env`, start the API, then from `backend/`:
```
python -m app.scripts.genie_chat
```
To try it without a key, set `AGENT_PROVIDER=test`; replies are labelled as mocked.
Settings, API and safety rules: `docs/AGENT.md`. No new migration is needed.

## Web app
`cd frontend`, `npm install`, `npm run dev` (API on port 8000).

Cart repair: `POST /api/cart/repair/suggestions` (read-only), then `POST /api/cart/repair/apply` with `{"dish_id","replacement_id"}` after user approval.

Local ports: MySQL 3310, API 8002 (`uvicorn app.main:app --port 8002`), web 5173. Set `AGENT_MCP_URL=http://127.0.0.1:8002/mcp`.
