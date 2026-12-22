# MCP client setup

Twiggy Genie serves MCP over Streamable HTTP at `http://localhost:8000/mcp`. Every request needs
`Authorization: Bearer <token>`.

**Verification status.** See the table at the end. No client has yet been verified against the
real application with MySQL, and MCP Inspector and Claude Desktop have not been tried at all.
Do not claim interoperability until you have run the steps below successfully.

## 1. Start the server

From `backend/`, after the README setup (MySQL, `.env`, migrate, import):

```
uvicorn app.main:app --port 8000
```

In a second terminal, so that order status advances:

```
python -m app.simulator.worker
```

## 2. Get an evaluation token

`POST /api/eval/token` creates a new user with the profile you send and returns exactly
`{"token":"<jwt>"}`.

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}'
```

PowerShell:

```powershell
$TOKEN = (Invoke-RestMethod -Method Post http://localhost:8000/api/eval/token `
  -ContentType "application/json" `
  -Body '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}').token
```

The token lasts 24 hours (`JWT_EVAL_EXPIRES_MINUTES`). A login token lasts 60 minutes. Treat
either like a password: never commit it.

## 3. Official Python MCP client

With the server running:

```
python -m app.scripts.mcp_check --url http://localhost:8000
```

It creates two users and checks the 401 without a token, the eight tools, a full order, user
isolation and replay refusal. It places one simulated order and cancels it. Every line must say
`PASS`.

## 4. MCP Inspector (needs Node.js)

```bash
npx @modelcontextprotocol/inspector --cli http://localhost:8000/mcp --transport http \
  --header "Authorization: Bearer $TOKEN" --method tools/list

npx @modelcontextprotocol/inspector --cli http://localhost:8000/mcp --transport http \
  --header "Authorization: Bearer $TOKEN" \
  --method tools/call --tool-name search_restaurants --tool-arg max_eta=45
```

For the web interface, run `npx @modelcontextprotocol/inspector`, choose Streamable HTTP, enter
the URL and add the `Authorization` header.

## 5. Claude Desktop, server on your own computer (needs Node.js)

Claude Desktop starts local servers as programs, so the `mcp-remote` package (a third-party
bridge, not part of the MCP SDK) forwards to your HTTP server.

Open Settings, then Developer, then Edit Config, and add this to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "command": "npx",
      "args": [
        "-y",
        "mcp-remote",
        "http://localhost:8000/mcp",
        "--transport",
        "http-only",
        "--header",
        "Authorization:${AUTH_HEADER}"
      ],
      "env": {
        "AUTH_HEADER": "Bearer PASTE_YOUR_TOKEN_HERE"
      }
    }
  }
}
```

Keep `Authorization:${AUTH_HEADER}` without a space: on Windows, spaces inside arguments can be
mangled. Quit Claude Desktop completely and reopen it. Then ask: "Search vegetarian restaurants
on Twiggy". When the token expires, paste a new one and restart.

## 6. Claude custom connector, server on public HTTPS

A custom connector connects from Anthropic's servers, so it **cannot reach `localhost`**.

1. Deploy behind HTTPS and set `MCP_ALLOWED_HOSTS` to the public host name, for example
   `api.example.com`. Without it `/mcp` answers 421.
2. In Claude, open Customize, then Connectors, and add a custom connector with the URL
   `https://api.example.com/mcp`.
3. Under Request headers add `Authorization` with the value `Bearer <token>`.

The server offers no OAuth sign-in. Nothing has been deployed or tried this way.

## 7. Cursor

`~/.cursor/mcp.json` (not tried):

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "http://localhost:8000/mcp",
      "headers": { "Authorization": "Bearer PASTE_YOUR_TOKEN_HERE" }
    }
  }
}
```

## Tools

| Tool | Arguments | Notes |
|---|---|---|
| `search_restaurants` | `city`, `cuisine`, `query`, `min_rating`, `max_price`, `max_eta`, `vegetarian`, `jain_friendly`, `spice_min`, `spice_max`, `include_closed`, `sort`, `page`, `page_size` | Closed restaurants left out by default |
| `get_menu` | `restaurant_id`, `compatible_only`, `vegetarian`, `jain_friendly`, `max_price`, `spice_min`, `spice_max`, `sort`, `page`, `page_size` | Database records |
| `add_to_cart` | `dish_id`, `quantity`, `budget` | Adds to the quantity already there |
| `view_cart` | none | |
| `preview_order` | `budget` | Returns `confirmation_id` and `next_step` |
| `place_order` | `confirmation_id` | |
| `track_order` | `order_id` (optional) | Without it, the latest order |
| `cancel_order` | `order_id` | Only while PLACED or ACCEPTED |
| `update_cart_item` | `dish_id`, `quantity` | Extra. 0 removes |
| `clear_cart` | none | Extra. Keeps the order budget |
| `get_food_safety_passport` | `dish_id` | Extra, from Phase 5 |

No tool takes a user id. Arguments a tool does not declare are ignored by the SDK.

A failure is a result with `is_error` true and text of the form
`Error executing tool <name>: CODE: message {details}`. Invalid argument types are reported by
the SDK as validation errors.

### Orders above ₹2,000

`place_order` refuses with `HIGH_VALUE_CONFIRMATION_REQUIRED` until the user approves it
outside MCP, using the same token and within the preview's five minutes:

```bash
curl -X POST http://localhost:8000/api/orders/confirm-high-value \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"confirmation_id":"<id from preview_order>","total":2058}'
```

## Verification record (2026-12-22)

| Check | Result |
|---|---|
| Official Python client, Streamable HTTP, real `/mcp` code, **fake services and no database** | `mcp_check`: all checks passed; `tests/test_mcp_transport.py`: passed |
| Official Python client against the real application and MySQL | **Not run** |
| MCP Inspector | **Not run** |
| Claude Desktop, custom connector, Cursor | **Not run** |
