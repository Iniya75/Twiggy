# Genie agent (Phase 7)

```
POST /api/genie/chat -> agent -> Gemini (google-genai)
                          |-> official MCP client -> /mcp -> services -> MySQL
```
The agent does restaurant, cart and order actions only through MCP, with the caller's own
token. It reads and writes the database only for the profile, conversations and usage logs.

## Setup
In `.env`:

| Setting | Default | Meaning |
|---|---|---|
| `GEMINI_API_KEY` | empty | Required for Gemini. Without it, chat answers 503 `AGENT_NOT_CONFIGURED` |
| `GEMINI_MODEL` | `gemini-3.8-flash` | Any function-calling model your key can use |
| `AGENT_PROVIDER` | `gemini` | `test` selects the keyword-based mock (development only) |
| `AGENT_MCP_URL` | `http://127.0.0.1:8000/mcp` | **Change if the API is not on port 8000** |
| `AGENT_TIMEOUT_SECONDS` | 60 | Per model or MCP request |
| `AGENT_MAX_MODEL_CALLS` / `AGENT_MAX_TOOL_CALLS` | 8 / 12 | Limits for one message |

From `backend/`, with `uvicorn app.main:app --port 8000` running:
```
python -m app.scripts.genie_chat
```
Each reply shows the provider and model that produced it.

## API (Bearer token)
`POST /api/genie/chat` takes `{"message": "...", "conversation_id": 1}`; omit the id to start.
It returns `reply`, `provider`, `model`, `mocked`, `tool_calls`, `preview`, `order`,
`high_value_confirmation`, `error` and `usage`. Model and MCP failures are HTTP 200 with
`error` set, because some tools may already have run. `409 CONVERSATION_BUSY` means an earlier
message is still being answered.

`GET /api/genie/conversations` and `GET /api/genie/conversations/{id}` list and show your own.

## Rules enforced in code
- `place_order` runs only when the user's **next** message after a preview is an explicit yes.
  The confirmation id is added by the agent; the model never receives it.
- Accepted: "yes", "yes place the order", "confirm", "go ahead", "ஆம்". "ok", "sure", a
  question or "yes but ..." are not. Any other reply drops the preview.
- After a yes, the approved cart cannot be changed or re-previewed in that message.
- Above ₹2,000 the user must also call `POST /api/orders/confirm-high-value` with the
  `high_value_confirmation` object, then say yes. No tool can do this.
- The preview and order receipt in the reply are built from MCP results, not by the model.
- A reply claiming an order was placed is replaced unless an order tool succeeded.
- "Replace", "swap" and similar block cart changes until the user's next reply.
- `cancel_order` needs the user to have mentioned cancelling.

## Schema conversion
MCP input schemas are reduced to a small JSON Schema subset and sent as
`parameters_json_schema`. `$ref` is inlined, nullable unions become optional fields, and
limits such as `gt` or `pattern` move into the description. The MCP server still validates.
All discovered tools are offered: the eight required ones plus `update_cart_item`,
`clear_cart` and `get_food_safety_passport`.

## Usage tracking
One `model_usage_logs` row per model call: model, input tokens, output tokens (including
thinking tokens), latency and error code. Tokens are empty when the provider reports none.
No cost is calculated.

## Limitations
- **Not yet run against live Gemini.** See `PROGRESS.md`.
- The yes, replace, cancel and false-claim checks are word rules, mainly English. Unusual
  wording may ask again, or (for replace and false claims) be missed.
- Not every unrequested removal is caught: only the replace rule and the system prompt cover it.
- No streaming yet (Phase 10). "Order my usual" needs preference memory (Phase 10).
- The last 12 turns go to the model; older tool results are dropped after 3 turns.
