# Twiggy Genie: Project Instructions

AI food ordering platform using MCP.

## Stack (required)
- Frontend: React, Vite, TypeScript, Tailwind CSS
- Backend: Python 3.12 (recommended), FastAPI
- Database: MySQL 8 with PyMySQL
- MCP: official Python MCP SDK 2.x (`mcp==2.3.0`), Streamable HTTP. Use `MCPServer`, not the v1 `FastMCP` API
- AI: official `google-genai` SDK. Model name comes from `GEMINI_MODEL`
- Auth: JWT. Tests: Pytest, Vitest. Deployment: Docker Compose

## Architecture
React -> FastAPI -> Gemini agent -> MCP client -> MCP server -> services -> repositories -> MySQL

- Routes and MCP tools are thin. Business rules live in `backend/app/services`.
- SQL lives only in `backend/app/repositories`.
- Frontend never calls Gemini, MCP or MySQL directly.

## Coding standards
- Type hints in Python, `strict` mode in TypeScript, Pydantic at every boundary.
- Small modules, explicit errors, structured logging without secrets.

## Database rules
- No SQLAlchemy or any other ORM.
- Parameterized SQL only. Never build SQL from user or model text. Allow-list sort columns.
- Money uses `DECIMAL`, never float. Orders use transactions and row locks.
- Never drop, truncate or recreate an existing database. Migrations are additive.

## Dataset rules
- `data/official/` is read-only. Never edit, reformat or "clean" those files.
- Never invent restaurants, dishes, intents or evaluation results.
- Test fixtures live under test folders and are clearly labelled as fixtures.
- Derived values are stored apart from official columns.

## Security
- Never print or commit `.env` or credentials.
- The user id comes from the verified JWT, never from a model or client tool argument.
- MCP server accepts only authenticated calls from the backend.
- Gemini output is untrusted. Validate every tool call. Placing an order needs explicit user confirmation.
- Allergy and diet checks are deterministic code. Missing data means "cannot verify", never "safe".
- No fake success responses. If Gemini, MCP or MySQL fails, return the failure.

## Testing
- Every change ships with tests. Unit tests mock Gemini. Integration tests use a separate test database.
- Record only tests that were actually run in `docs/PROGRESS.md`.

## Dataset facts
- Source files: `data/official/` (JSON default, CSV alternative). Spice levels are 0-5.

## Commands
- From `backend/`: `python -m app.scripts.migrate`, `python -m app.scripts.import_dataset`, `python -m pytest`
- API (Phase 2 onward): `uvicorn app.main:app --reload --port 8000`
- Frontend (when added), from `frontend/`: `npm run dev`, `npm test`
