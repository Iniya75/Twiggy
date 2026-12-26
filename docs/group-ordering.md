# Group ordering

Group ordering uses separate `group_orders`, `group_participants`, `group_order_items`, and `group_action_requests` tables. `init_db()` creates these tables for both supported database adapters, so deployments apply the schema at application startup. Group links contain a 256-bit random invitation secret; only its SHA-256 digest is stored.

## API

All endpoints require the existing bearer authentication except that the invitation value is supplied to the authenticated join endpoint.

| Method and path | Purpose |
| --- | --- |
| `POST /api/groups` | Owner creates a group for an open restaurant in their profile city. Returns the group, invitation URL and token. |
| `POST /api/groups/join` | Authenticated user joins using `{ "invite_token": "…" }`; city must match. Rejoining is idempotent. |
| `GET /api/groups/{group_id}` | Joined participants read participants, item contributions and totals. |
| `POST /api/groups/{group_id}/items` | Adds to the caller’s contribution. Accepts `request_id` to deduplicate retries. |
| `PATCH /api/groups/{group_id}/items/{dish_id}` | Sets the caller’s quantity. |
| `DELETE /api/groups/{group_id}/items/{dish_id}` | Removes the caller’s contribution for that dish. |
| `POST /api/groups/{group_id}/close` | Owner locks the group for checkout. |
| `POST /api/orders/preview` | Existing preview endpoint accepts optional `group_id`; only the owner can preview a locked group. |
| `POST /api/orders` | Existing confirmation endpoint places the unchanged, approved group order once. |

Groups expire four hours after creation. Restaurant, city, participant membership, dish availability, dietary restrictions, item ownership and open/locked status are rechecked on the backend. Add operations serialize on the group row (or SQLite write transaction), and an idempotency request ID prevents an add retry from incrementing quantity twice. Each participant can contribute at most 20 of one dish.

## Checkout and Genie

The owner locks the group before checkout. The order preview is bound to the exact shared cart, owner, delivery address and payment method using the existing five-minute confirmation record. The existing HITL flow asks the owner to approve or reject; only that owner can consume the confirmation. Participants cannot mutate the locked cart or approve checkout. Successful placement marks the group `PLACED` and uses the existing order, delivery assignment and payment implementation.

Genie exposes MCP tools for group creation, joining, summaries, personal contribution updates, closing and owner-only preview. It calls the same authenticated backend checks as the UI. Ordinary personal cart routes remain separate.

## Invitation handling

Treat invitation URLs as bearer secrets. Share them only with intended participants, and do not copy them into logs. The raw token is returned only when the owner creates the group; the database stores its digest. Application links use `/?group=<token>` and the frontend submits it after the user is authenticated.
