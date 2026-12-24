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

## Remaining for production acceptance

- Start the Compose stack on a host with Docker Engine and verify imported counts against MySQL 8 and Redis readiness.
- Run the real-browser order journey across desktop/mobile, including Tamil, Hindi, transliteration, microphone permission, TTS voices, COD and demo QR. Browser microphone and speech output were not exercised in this environment.
- Run at least 25 official intents through a live Gemini + MCP session after providing a fresh valid Gemini key and working network access. Do not treat the offline preflight as an end-to-end evaluation.
- Review the source image quality: the supplied 512×512 files are crops from a generated collage; sharper originals are needed for genuinely crisp, verified restaurant photography.
