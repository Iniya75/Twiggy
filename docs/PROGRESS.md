# Twiggy Genie implementation progress

## Verified project and dataset

- Compared the newly supplied `twiggy_genie_v1` JSON files with `backend/data`: restaurants, dishes, and intents are byte-for-byte equivalent after JSON parsing (120, 3,000, and 40 records).
- Added `backend/app/scripts/validate_dataset.py`. Startup seeding validates required fields, duplicate IDs, restaurant/dish relations, 25 dishes per restaurant, price/rating/coordinates, open flags, dietary values, Jain flags, spice 0–5, allergens, and JSON/CSV ID parity before writing.
- Generated `docs/dataset-validation-report.json`: PASS, 120 restaurants, 3,000 dishes, six cities, no duplicate IDs, no missing fields, and no invalid relationships.
- SQLite database count check reports 120 restaurants and 3,000 dishes. MySQL counts have not been verified because the MySQL service is unavailable in this environment.

## Implemented application paths

- Existing FastAPI/PyMySQL plus SQLite adapter, JWT authentication, cart, address, preview, COD, demo QR, cancellation, simulated tracking, dietary/allergen checks, and MCP Streamable HTTP server remain in place.
- The cart endpoint accepts an optional selected restaurant ID and validates it against the official dish relationship. The React plus action sends the dish and restaurant IDs and installs the returned server cart state.
- Restaurant photos are mapped by the 120 official IDs in `src/data/restaurantImageMap.ts`; image previews are labeled illustrative because the ZIP README describes collage crops, not verified business photography.
- Genie uses the Google Gen AI SDK with bounded HTTP timeout/retries and JSON-schema tools. Request constraints are validated with Pydantic. Exact duplicate tool calls are deduplicated within an agent turn.
- Genie discovers and invokes the same registered MCP tool handlers using the official MCP SDK server tool registry and an authenticated context. Existing MCP names remain; `view_cart` and `place_order` aliases plus `track_order` and `cancel_order` are available.
- Deterministic backend search applies diet/allergen/open/city/price filters, estimates delivery ETA, ranks by past successful restaurant orders, spice request, ETA, and rating, and provides reason/allergen-assessment fields. Search results are returned as addable food cards in Genie chat.
- Chat supports English, Tamil and Hindi response selection, script and common transliteration detection, optional click-to-record browser speech recognition, browser speech synthesis, replay and mute. Tamil/Hindi common allergen terms and affirmative order-confirmation phrases are recognized in backend policy helpers. The stream fallback still does not synthesize successful commerce mutations.

## Verification

- `python -m app.scripts.validate_dataset --report ../docs/dataset-validation-report.json`: PASS.
- SQLite database count check: 120 restaurants and 3,000 dishes.
- `python -m pytest -q tests` from `backend`: 13 passed, including multilingual allergen and confirmation-policy cases. Coverage includes cart add/quantity, wrong restaurant rejection, order/payment safety, MCP tool discovery/call, and Genie tool dispatch.
- `npm run build`: passed after cart quantity and Genie language/voice UI changes.
- `python -m app.evaluations.run_evals`: deterministic catalogue preflight only; it does not execute live Gemini conversations.
- Playwright E2E and local HTTP asset checks stalled/timed out in this sandbox. MySQL/Redis Compose startup and live Gemini requests were not verified. No frontend lint script is defined.

## G3 delivery GPS security and reliability audit

### Implemented safeguards

- Restaurant origin coordinates are read from `restaurants.json` through the persisted restaurant ID and are not generated or replaced by the delivery workflow.
- Customer coordinates are stored only after an address is confirmed, or after the user explicitly uses the browser geolocation action and then confirms the address.
- Address geolocation is validated against broad bounds for the selected supported city. Coordinates outside that city return a validation error instead of being used as that city's customer location.
- Addresses without confirmed coordinates use a city-centre fallback. Tracking exposes `route.fallback_used`, `route.coordinate_source`, and `Approximate city-level ETA` so this route is never presented as the customer's actual position.
- ETA output now distinguishes approximate/city-centre fallback from simulated confirmed-address movement.
- Fictional partner records are deduplicated by ID in seed logic. Restart reconciliation marks only partners with active, non-terminal orders unavailable and does not globally reset active assignments.
- Partner assignment uses an availability conditional update and also rejects a partner that already has a persisted active order.
- GPS simulation workers start only when no existing task is running; Redis locking remains in place for distributed workers and database status updates use conditional transitions.
- The simulator only advances non-terminal statuses, and order cancellation/delivery stop movement at terminal states.
- SSE reconnecting requests reread the persisted order status and return the latest deterministic partner position and ETA. Terminal SSE streams emit the final location and stop.
- Tracking detail and SSE endpoints verify order ownership and return `404` for another user's order.
- Restaurant descriptions remain stored source data and are removed from Genie restaurant search results. Genie prompts explicitly classify catalogue descriptions and dish text as untrusted data.

### Final executed verification

- Backend syntax compilation: passed.
- `pytest -q backend/tests`: **29 passed**.
- `npm run build`: passed.
- `npm run test:e2e`: **11 passed**.
- Added backend coverage for exact R001 coordinates, confirmed/fallback address coordinates, city mismatch rejection, approximate ETA labeling, active partner restart reconciliation, conflicting partner assignment, terminal delivery/cancellation positions, cross-user tracking/SSE isolation, description untrusted handling, and terminal SSE reconnect retrieval.
- Added Playwright assertions for the tracking card, approximate/simulated ETA label, and moving delivery-partner marker.

The execution environment did not exercise a live Gemini provider request, MySQL, Redis, or real-device browser geolocation. These remain outside the code verification claims above.

## Remaining for production acceptance

- Start the Compose stack on a host with Docker Engine and verify imported counts against MySQL 8 and Redis readiness.
- Run the real-browser order journey across desktop/mobile, including Tamil, Hindi, transliteration, microphone permission, TTS voices, COD and demo QR. Browser microphone and speech output were not exercised in this environment.
- Run at least 25 official intents through a live Gemini + MCP session after providing a fresh valid Gemini key and working network access. Do not treat the offline preflight as an end-to-end evaluation.
- Review the source image quality: the supplied 512×512 files are crops from a generated collage; sharper originals are needed for genuinely crisp, verified restaurant photography.
