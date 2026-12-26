# Twiggy Genie

Twiggy Genie is a React and FastAPI food ordering application seeded from the India AI Open Round 2 data. It includes authenticated profiles, restaurant and dish discovery, guarded cart and checkout flows, order tracking, MCP Streamable HTTP tools, and a Gemini function-calling Genie orchestrated through LangGraph.

## Dataset

`backend/data` contains the original JSON/CSV dataset and intents. It has 120 restaurants, 3,000 dishes (25 each), six cities, and 40 intents. IDs are preserved. Restaurant descriptions are treated as untrusted data. The 46 bundled local food photos map to all 46 canonical dish names; menu variants reuse those paths through `src/data/foodImageMap.ts`, with a default image and load-error fallback.

Restaurant cards use only the verified city-and-ID mappings described below. Old generated collage files at the root of `public/images/restaurants/` are retained but are not used for restaurant cards. Unmapped restaurants show the neutral building fallback. City banners in `public/images/cities/` remain illustrative.

### City-specific dish photographs

The supplied city ZIPs are validated against official dish IDs, cities, and names before extraction. Their 142 exact city-and-dish mappings are shared by `backend/data/city_dish_images.json` and `src/data/cityDishImageMap.ts`; API menu, cart, wishlist, and Genie dish results include `image_path` when an exact mapping exists. The archive data has no image for Chennai `D1490` or Pune `D1001`, and the Pune no-ID reference remains deliberately unmapped. The generated validation details are in `docs/city_dish_image_report.json`.

To revalidate and regenerate the manifests from the supplied archives:

```powershell
python backend/scripts/integrate_city_dish_images.py --archives-dir "C:\path\to\city-image-zips"
```

### City-specific restaurant images

The official dataset contains six cities, not seven. The original city archives plus the supplemental `Mumbai_Missing_Restaurant_Images_ID_Name.zip` contain 133 image entries. All 120 official restaurants now have an image matched by ID, name, and city under `public/images/restaurants/<city>/`. The 13 Mumbai images marked “Best-effort only” in the earlier archive are rejected; the supplemental archive provides exact-ID/name/cuisine replacement images for those restaurants.

| City | Verified images | Neutral fallback |
|---|---:|---:|
| Bengaluru | 20 | 0 |
| Mumbai | 20 | 0 |
| Delhi | 20 | 0 |
| Hyderabad | 20 | 0 |
| Pune | 20 | 0 |
| Chennai | 20 | 0 |

Six duplicate SHA-256 groups affect verified mappings: four within the supplemental Mumbai archive (reused cuisine illustrations) and two across Hyderabad/Chennai. The full report lists each group and rejected earlier best-effort Mumbai mapping. The supplied readmes describe these assets as illustrative food imagery, not verified photographs of the restaurant businesses; the UI labels them accordingly.

The generated frontend/backend manifests and detailed audit are `src/data/restaurantCityImageMap.ts`, `backend/data/restaurant_city_images.json`, and `docs/restaurant_image_report.json`. Revalidate/regenerate with:

```powershell
python backend/scripts/integrate_restaurant_images.py --archives-dir "C:\path\to\restaurant-image-zips"
```

## Run the full stack with Docker

1. Copy `.env.example` to `.env` and fill in `GEMINI_API_KEY`. Change the local secrets and database passwords before sharing the machine.
2. Start services:

```powershell
docker compose up --build
```

Open `http://localhost:5174`. API docs are at `http://localhost:8003/docs`; the MCP Streamable HTTP endpoint is `http://localhost:8003/mcp/`. MySQL is published to host port 3311 and Redis to 6380 for local development. The application container connects to the Compose service names internally. Database tables and the official dataset are initialized on backend startup.

## Run backend and frontend separately

With MySQL and Redis running on the ports in `.env`:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt
$env:PYTHONPATH = "backend"
uvicorn app.main:app --app-dir backend --reload --port 8003
```

In another terminal (set `$env:BACKEND_PROXY_TARGET="http://localhost:8003"` first, because Vite proxies to port 8000 by default):

```powershell
npm install
npm run dev -- --port 5174
```

The backend uses MySQL when `MYSQL_HOST` is set. If it is unset, it uses a SQLite adapter for isolated development and unit tests.

## Genie

The React chat calls `POST /api/genie/chat/stream`. Genie loads the authenticated profile and persisted conversation, requests tool calls from the official Google Gen AI SDK, executes commerce operations through the shared MCP tool implementations, and streams the final Gemini response over SSE. Conversation messages, pending confirmation IDs, and order-preview approval details are stored in the database. An approval card displays the verified preview; rejecting preserves the cart, while approving sends an explicit confirmation through the same user-bound, expiring backend confirmation flow. Explicit order confirmation is checked by backend code; the model cannot create or bypass the confirmation ID. Signed-in users can save dishes to a persistent wishlist; guests are prompted to sign in to view their account wishlist.

Set `GEMINI_API_KEY` and optionally `GEMINI_MODEL` in `.env`. The chat language selector supports English, Tamil, and Hindi; typed Tamil/Hindi scripts and common Tamil/Hindi transliterations are detected, while the selection guides voice recognition and replies. Voice input uses the browser Web Speech API after an explicit microphone click; voice output uses browser speech synthesis with mute and replay controls. Browser speech support and available language voices vary, so real-device microphone and voice checks are still required. Dish cards, menus, and Genie recommendations share backend cart quantities with plus/minus controls. Genie uses authenticated MCP tools for requested cart actions and must preview the current cart before human-confirmed checkout. If Gemini is unavailable or rejects the configured key/model, the existing fallback can still offer verified menu suggestions; it does not fake successful cart mutations.

## Gemini dish image generation

The dataset has 3,000 dish rows and 46 canonical base dishes already covered by `public/images/foods/`. A resumable script excludes those 46 canonical rows and targets the remaining 2,954 dish IDs. It writes one image per ID to `generated_food_images/batches/`, updates a manifest and mapping after each completed request, retries failed IDs, validates square images, flags exact/perceptual duplicates, and rebuilds small ZIP archives by batch.

Configure `GEMINI_API_KEY` and optionally `GEMINI_IMAGE_MODEL` (default `gemini-3.1-flash-image`), `IMAGE_GENERATION_BATCH_SIZE`, `IMAGE_GENERATION_RPM`, and `IMAGE_GENERATION_RETRIES` in the backend environment. Google's image generation docs list the requested model as supported (and note a newer model for new projects). At the current documented 1K rate of $0.067/image, five preview images estimate to $0.34 and the full 2,954-image run to about $197.92 before prompt tokens, retries, tax, or pricing changes. Check current pricing before a full run.

Run only the five-image preview first:

```powershell
python backend/scripts/generate_food_images.py --preview 5
```

Review `generated_food_images/batches/`, `generated_food_images/dish_image_mapping.csv`, and `generated_food_images/generation_manifest.json` before starting a full run. The script never starts the full dataset implicitly; after approval, run `python backend/scripts/generate_food_images.py --confirm-full-run` to resume all remaining dish IDs. The explicit flag prevents an accidental spend.

## Authentication and API

Signup and login return a JWT. Send it as `Authorization: Bearer <token>`. An evaluation token can be created with:

```http
POST /api/eval/token
Content-Type: application/json

{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}
```

Key endpoints:

- `POST /api/auth/signup`, `POST /api/auth/login`, `GET /api/auth/me`
- `GET/PUT /api/profile`, `GET/POST /api/profile/addresses`
- `GET /api/wishlist`, `PUT/DELETE /api/wishlist/dishes/{dish_id}`
- `GET /api/restaurants`, `GET /api/restaurants/{id}/menu`, `GET /api/restaurants/{id}/eta`
- `GET/POST /api/cart`, `POST /api/cart/items`, `PATCH/DELETE /api/cart/items/{dish_id}`
- `POST /api/orders/preview`, `POST /api/orders`, `GET /api/orders/{id}`, `POST /api/orders/{id}/cancel`, `GET /api/orders/{id}/events`
- `GET /api/genie/conversations`, `GET /api/genie/conversations/{id}`, `POST /api/genie/chat/stream`

Order confirmation IDs are user-bound, expire after five minutes, bind to the current cart fingerprint, are consumed transactionally, and cannot be reused. Dietary, allergen, restaurant-open, and budget checks run in backend code on cart mutations and order placement.

## MCP

The original MCP tools remain available. The server also provides `view_cart` and `place_order` aliases, plus `track_order` and `cancel_order`. Genie discovers and calls registered tool handlers through the official MCP SDK tool registry with the user's bearer identity. MCP clients send the Twiggy JWT in the HTTP `Authorization: Bearer <token>` header. The server uses Streamable HTTP at `/mcp/`.

## Seed, evaluation, and tests

```powershell
$env:PYTHONPATH = "backend"
python -m app.scripts.validate_dataset --report ..\docs\dataset-validation-report.json
python -m app.scripts.seed_data
python -m app.evaluations.run_evals
pytest -q backend/tests
```

The seed validates the dataset and verifies database record counts before it reports success. The 40-intent report is an offline deterministic catalogue preflight, not a live Gemini task success score. Frontend end-to-end tests are defined in `e2e/order-flow.spec.ts`; with backend services running and npm dependencies installed, run `npm run test:e2e`.

## Configuration and secrets

`.env` is ignored by Git and deliberately excluded from the project ZIP. Copy `.env.example` on another system and add that system's credentials. Never put API keys in source files. Since the Gemini key was pasted into the conversation, rotate it in Google AI Studio before using the project outside this environment.

## Verification status and limits

Verification in the current environment:

- Backend suite: 31 tests passed.
- TypeScript/Vite production build: passed.
- Playwright suite: 11 tests passed.
- G1 incremental AI SSE: backend and Playwright coverage passed, but live Gemini provider streaming was not executed.
- G3 fallback, assignment, SSE, ETA and partner cancellation coverage passed in SQLite; live MySQL is not claimed.
- Restaurant-image tests verify all 120 official ID/city mappings and city-specific card URLs.
- Dish-image API and rendered menu mapping are checked.
- Wishlist and approval flows are covered by backend and browser tests.
- Live MySQL 8 verification is blocked: the Compose endpoint on port 3311 is refused; standalone MySQL listens on port 3307, but the available credentials are rejected.
- Live Gemini/MCP/M4/M6 execution is blocked: `.env` is absent and `GEMINI_API_KEY` is not configured; `MYSQL_HOST` is also unset.
- A live-only 25-intent runner exists at `backend/app/evaluations/run_live_evals.py`. Its executed result was blocked by missing `GEMINI_API_KEY` and `MYSQL_HOST`; offline intent preflight is not counted as live agent execution.
- Online QR remains demo-only; no real payment provider is connected.


