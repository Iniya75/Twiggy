# Inspection of the Phase 4 upload (2026-12-22)

Done on the uploaded zip before any change. The uploaded `CLAUDE.md` matches the copy inside it.

## 1. Stack and architecture
- Python, FastAPI, Pydantic 2, PyMySQL with parameterized SQL (no ORM), MySQL 8, PyJWT,
  Argon2, official MCP SDK, Pytest.
- Layers: `api` -> `services` -> `repositories` -> MySQL; rules in `guardrails`, `commerce`
  and `eta`; a separate order-status worker.
- No frontend, Gemini integration or product `/mcp` server.

## 2. Dependencies
`requirements.txt` gives ranges; only `mcp==2.3.0` is pinned. There is no lock file.
Installed for this inspection (`pip check`: no broken requirements):

PyMySQL 1.2.4, pydantic 2.14.4, python-dotenv 1.2.4, fastapi 0.168.4, uvicorn 0.58.0,
PyJWT 2.15.1, argon2-cffi 25.1.0, email-validator 2.4.0, mcp 2.3.0, httpx 0.29.0,
pytest 9.2.0; ruff 0.17.8 (used for checks, not listed in the file).

## 3. Environment and database
- `.env.example` lists the database, JWT, ETA and commerce settings. No `.env` or secret is in
  the zip. `GEMINI_API_KEY` is unused; the `GEMINI_MODEL` value was not verified.
- Six migrations. Import into an empty database: imported, then verified.
- `docker-compose.yml` starts MySQL only (8.4; tests here used 8.0.46).

## 4. Tests on the unchanged upload
| Check | Result |
|---|---|
| `python -m pytest` in `backend/` | 234 passed |
| `python -m pytest scripts/tests` | 4 passed |
| `ruff format --check app tests` | Clean |
| `ruff check app tests` | 1 finding in `tests/conftest.py` |

## 5. Feature status
| Area | Status |
|---|---|
| Dataset import (Phase 1) | Complete |
| Auth, profile, `/api/eval/token` (Phase 2) | Complete; MCP token check uses a probe server |
| Catalogue and ETA (Phase 3) | Complete |
| Cart, checkout, worker (Phase 4) | Complete |
| Guardrails (Phase 5) | Partial: diet, allergen and preview budget checks existed |
| MCP server, agent, frontend (Phases 6-8) | Missing |
| Advanced features, streaming, memory (Phases 9-10) | Missing |
| Evaluation and release (Phases 11-12) | Missing |

## 6. Findings
Fixed in Phase 5:
1. The cart accepted items above the budget; only preview and placement refused.
2. A budget sent with one request was forgotten by the next.
3. JSON `null` or an unrecognised allergen in a dish caused an error in the cart, and `null`
   passed the search filter for allergic users. Current official data has neither.
4. `HIGH_VALUE_THRESHOLD` could be set above 2,000.
5. Menus showed dishes the profile cannot eat unless `compatible_only=true` was sent.
6. No Food Safety Passport.

Still open:
- `docs/MCP_CLIENT_SETUP.md`, `EVALUATION.md`, `DEVELOPMENT.md`, `DEPLOYMENT.md` and
  `TECHNICAL_WALKTHROUGH.md` do not exist yet.
- No frontend, CI workflow, backend container, CORS setup or rate limiting.
- Layout differs from `CLAUDE.md`: migrations and scripts are under `backend/app/`.
- The dataset README says spice 1-5; the files contain 0-5.
- Tables `user_preferences`, `conversations`, `model_usage_logs` and `payments` are unused.
- Nothing has been verified on Windows, with Docker Compose or on MySQL 8.4.
