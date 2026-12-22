# Twiggy Genie: Implementation Plan

Status: dataset reviewed. `CLAUDE.md` is now the requirements document.

> Phase numbers: follow `CLAUDE.md` section 18 (3 Commerce APIs, 4 Cart and checkout, 5 Guardrails, 6 MCP, 7 Agent, 8 Frontend, 9 Advanced features, 10 Streaming and memory, 11 Evaluation, 12 Release). The table below is the older numbering and is kept for history.

## Layout
```
backend/app/{main.py,config.py,api,services,repositories,mcp_server,agent}
backend/{sql,scripts,tests}
frontend/src/{api,components,pages,features}
data/official/   (read-only)
docs/  scripts/  docker-compose.yml  .env.example
```

## Phases
| # | Phase | Deliverables | Done when |
|---|-------|--------------|-----------|
| 0 | Audit | Instructions, plan, progress, audit script | Audit report reviewed |
| 1 | Database and import | Schema, migrations, importer, Compose MySQL | Import verified by SELECT on your machine |
| 2 | API foundation and auth | FastAPI, health, register, login, JWT | Auth and access tests pass |
| 3 | Catalog | Restaurant and dish search, menus | Filter tests pass |
| 4 | Core ordering | Cart, checkout, order history | Transaction tests pass |
| 5 | MCP | Tools over Streamable HTTP, service authentication | MCP client integration tests pass |
| 6 | Agent | Gemini tool loop (manual execution), guardrails, confirmation step | Mocked tests plus one live smoke test |
| 7 | Frontend | Auth, browse, chat, cart, orders | Vitest and manual flow pass |
| 8 | Food Safety Passport | Saved allergies and diet, enforced in search, cart, checkout and agent | Unsafe and unknown cases tested |
| 9 | Budget Optimizer and Cart Repair | Deterministic combinations within budget; replacements for invalid items, applied only on approval | Price boundary tests pass |
| 10 | ETA Confidence | Range, confidence level and reasons from available fields | Formula tests; no unmeasured accuracy claims |
| 11 | Voice Genie | Tamil (ta-IN) and English (en-IN) input and replies, editable transcript | Tests plus manual microphone check |
| 12 | Release | 40-intent evaluation, end-to-end tests, Docker, README, ZIP | Real results recorded; clean-machine run |

## Decisions
- Gemini never touches the database. It only requests MCP tools.
- Model: `GEMINI_MODEL=gemini-3.8-flash` as a starting value. Check your key's quota in Google AI Studio.
- Voice: browser Web Speech API first (support varies by browser), with typing as fallback.
- Secrets: `.env` (ignored by Git), documented in `.env.example`.

## Risks
- No delivery history or travel times in the dataset; ETA is an estimate from preparation time and distance.
- Free-tier Gemini limits can slow the 40-intent run, so it must be resumable.
- MCP v2 differs from most online tutorials.
