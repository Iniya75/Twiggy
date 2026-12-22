# Architecture (as of Phase 5)

```
REST client -> FastAPI (app/api) -> services -> repositories -> MySQL 8
Simulator worker (app/simulator) -> services.orders -> repositories -> MySQL 8
```

| Module | Role |
|---|---|
| `api` | Thin routes and authentication |
| `services` | Business rules; `pricing` is the one place that prices and checks a cart |
| `repositories` | Parameterized SQL for requests |
| `guardrails`, `commerce`, `eta` | Diet, allergens, budget, availability, errors, ETA |
| `safety` | Food Safety Passport, built on `guardrails` |
| `mcp_server` | Passport tool, ready for the Phase 6 server |
| `scripts` | Migrations and dataset import |

Concurrency: cart, preview and placement writes first lock the user's row, so one user's
requests run one at a time. The worker locks one order at a time with `SKIP LOCKED`, and
cancellation locks the same row.

Planned, not built: the `/mcp` server, Gemini agent, React frontend.
