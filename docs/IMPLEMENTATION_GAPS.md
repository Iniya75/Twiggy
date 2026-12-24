# Implementation and verification status

| Area | Current implementation | Verified here | Remaining |
|---|---|---|---|
| Official dataset | JSON primary, CSV ID parity; startup validation and id-preserving upserts | Validation report PASS; SQLite counts 120/3,000 | Verify MySQL 8 row counts on Compose |
| Search and safety | Gemini function tools; Pydantic-validated constraints; server hard filters for profile diet, allergens, open restaurants, city, budget and ETA | Unit tests and deterministic preflight | Live Gemini interpretations and all 40 intents end-to-end |
| Recommendations | Deterministic ranking by delivered restaurant history, spice request, ETA and ratings; explanation and allergen-data status | Code path and backend tests | User-level conversation quality against live API |
| Cart/checkout | Authenticated FastAPI APIs, user/cart ownership, selected restaurant check, quantity merge, preview-bound confirmation, COD and demo QR | SQLite API suite: 12 passed | Browser flow and MySQL concurrency run |
| Gemini | Official google-genai SDK, timeout/retry settings and deterministic fallback | SDK orchestration test uses stubbed provider | Live network/key validation and token/cost measurement |
| LangGraph | Existing StateGraph loads context and runs the agent workflow | Installed graph path exercised in tests | Expand graph into separately named conditional nodes if required by deployment review |
| MCP | Streamable HTTP server; Genie discovers and calls the same registered SDK tool handlers with bearer identity; old names plus requested aliases | MCP discovery/call test passed | External MCP client test against Compose/MySQL |
| Restaurant images | 120 ID-mapped, 512×512 illustrative crops; cards and details use the map | All IDs map to existing JPEGs; frontend build passed | Source ZIP crops themselves are soft/collage-derived; replace with independent high-resolution photos for crisp results |
| Evaluation | Official 40 fixtures used for deterministic catalogue preflight | Preflight report distinguishes offline checks from live runs | Live evaluation of at least 25 intents needs a valid key/network |
| Frontend | Restaurant cards, cart and Genie recommendation cards integrated | TypeScript/Vite build passed | Browser run stalled; no lint script exists |
