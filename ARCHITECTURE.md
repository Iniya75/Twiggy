# Architecture (as of Phase 4)

```
REST client -> FastAPI (app/api) -> services -> repositories -> MySQL 8
Simulator worker (app/simulator) -> services.orders -> repositories -> MySQL 8
```

| Module | Role |
|---|---|
| `api` | Thin routes and authentication |
| `services` | Business rules; `pricing` is the one place that prices and checks a cart |
| `repositories` | Parameterized SQL for requests |
| `guardrails`, `commerce`, `eta` | Diet, allergens, availability, errors, ETA |
| `scripts` | Migrations and dataset import |

Concurrency: cart, preview and placement writes first lock the user's row, so one user's
requests run one at a time. The worker locks one order at a time with `SKIP LOCKED`, and
cancellation locks the same row.

Planned, not built: MCP server, Gemini agent, React frontend.
