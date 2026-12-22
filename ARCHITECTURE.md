# Architecture (as of Phase 7)

```
REST client -> FastAPI (app/api) -> services -> repositories -> MySQL 8
MCP client  -> FastAPI /mcp (app/mcp_server) -> services -> repositories -> MySQL 8
Chat client -> FastAPI /api/genie (app/agents) -> Gemini
                                      |-> MCP client -> /mcp
Simulator worker (app/simulator) -> services.orders -> repositories -> MySQL 8
```

| Module | Role |
|---|---|
| `api` | Thin routes and authentication |
| `services` | Business rules; `pricing` is the one place that prices and checks a cart |
| `repositories` | Parameterized SQL for requests |
| `guardrails`, `commerce`, `eta` | Diet, allergens, budget, availability, errors, ETA |
| `safety` | Food Safety Passport, built on `guardrails` |
| `mcp_server` | MCP tools over the same services as REST; identity from the bearer token |
| `agents` | Gemini tool loop over MCP, consent checks, providers; see `docs/AGENT.md` |
| `scripts` | Migrations and dataset import |

Concurrency: cart, preview and placement writes first lock the user's row, so one user's
requests run one at a time. The worker locks one order at a time with `SKIP LOCKED`, and
cancellation locks the same row.

Planned, not built: React frontend.

Cart repair: `POST /api/cart/repair/suggestions` (read-only), then `POST /api/cart/repair/apply` with `{"dish_id","replacement_id"}` after user approval.
