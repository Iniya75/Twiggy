# Architecture

## Services

- React/Vite client uses JSON APIs and SSE for Genie and order status.
- FastAPI implements auth, user-scoped profiles, catalog, cart, order, addresses, and conversation APIs.
- MySQL 8 is the persistent source of truth when `MYSQL_HOST` is configured. SQLite remains a development/test adapter.
- Redis provides a distributed lease for the order lifecycle worker. If Redis is unavailable, MySQL conditional status updates prevent duplicate transitions.
- The official MCP SDK retains the original eight tool names and adds an absolute cart quantity update at `/mcp/` over Streamable HTTP.
- Genie uses the Google Gen AI Python SDK for function selection and streaming responses. LangGraph provides `load_user_context → understand_and_execute` orchestration; conversation messages and pending confirmation state persist in MySQL.

## Commerce and safety

The browser and Genie call shared service functions. MCP mutations and agent-selected tools use the same backend code. Dish diet and allergen checks, closed restaurant checks, saved budget validation, ownership, and confirmation checks are deterministic server rules. Catalogue descriptions are excluded from Genie search results and otherwise remain untrusted.

Order flow: read owned cart → validate profile restrictions and open restaurant → create five-minute confirmation ID with cart fingerprint → user explicitly confirms → lock confirmation/cart/profile rows → revalidate restrictions, profile budget, and cart snapshot → atomically consume the confirmation and create the order/history → clear cart. MySQL row locks and a conditional confirmation update prevent concurrent replay. SQLite tests exercise the same business contract.

## Genie

The authenticated route loads profile context and recent conversation history, then runs a LangGraph state graph. Gemini chooses from declared restaurant, menu, dish, cart, preview, confirmation, tracking, and cancellation operations. The backend dispatches through the MCP tool implementations for the eight existing tools; tracking and cancellation use the existing REST service functions. Tool events are emitted from actual dispatch results. Gemini never writes directly to the database. The only order confirmation path is a backend generated, user-scoped, unexpired preview token plus a clear confirmation utterance.

The graph does not currently use a LangGraph database checkpoint saver. Its conversation history and confirmation state are persisted in the application tables, which allows page refresh and continuation but does not yet support resumable in-flight model execution.

## Delivery and events

ETA uses Haversine distance and configured travel speed. Missing coordinates use deterministic city center coordinates. The order simulator advances persisted states on a configurable timer. Redis coordinates replicas when available, and SSE reads persisted MySQL status history so Redis restarts do not lose order events.

## Deployment boundary

The compose file starts MySQL, Redis, API, and frontend. This workspace could not start Docker Engine, reach the Gemini endpoint, or install npm dependencies. MySQL/Redis production behavior and browser build/E2E therefore require verification on a system with those services and network access.
