# Security (as of Phase 4)

## In place
- Passwords: Argon2id (argon2-cffi). Evaluation users store no usable hash and cannot log in.
- Tokens: HS256 JWT with `sub`, `jti`, `iat`, `exp`, `iss`, `aud`, all required. Logout revokes the `jti`.
- Identity comes only from the verified token. No route accepts a user id.
- REST and MCP share one check (`app/auth/session.py`).
- `JWT_SECRET` comes from the environment or `.env`, minimum 32 bytes. The app does not start without it.
- Validation errors do not echo input. Database errors return a generic 503.

## Added in Phase 3
- Catalogue and ETA routes need a valid token. Diet and allergens come from the token's user, never from a parameter, and request filters can only narrow them.
- Search and menu SQL uses parameters only. Sort names come from an allow-list. `LIKE` wildcards in search text are escaped. Unknown query parameters are rejected.
- Restaurant descriptions are returned unchanged and marked with `description_flagged`. No code reads a description to make a decision. The six flagged restaurants are tested.
- Closed restaurants: one rule (`commerce/availability.py`), tested for all nine. Carts and checkout enforce it.
- `profile_fit` is a metadata comparison only; it does not prove a kitchen is free of an allergen.

## Not in place
- `POST /api/eval/token` is unauthenticated by design. Anyone who can reach it can create users.
- No rate limiting on signup, login or the evaluation endpoint.
- No HTTPS in the app: terminate TLS in front of it before exposing it.
- No refresh tokens, password change or account deletion.
- Changing `JWT_SECRET` signs out every user.

## Added in Phase 4
- Confirmation ids are 256-bit random values; only their SHA-256 hash is stored. Each is owned
  by one user, expires, is single use, and is tied to the cart version and a price snapshot.
- Placement is one transaction: lock the user, recheck everything, consume the confirmation,
  insert the order. A failure commits nothing.
- Duplicate protection: per-user row lock, single-use update, unique `orders.confirmation_id`
  and unique `(user_id, idempotency_key)`.

## Limits of the confirmation design
- The server cannot tell whether a person or a program sent a request. The confirmation id and
  the high-value step are application state that a boolean cannot replace, but **any holder of
  the bearer token can call both endpoints**. The agent (Phase 7) and MCP server (Phase 6) must
  not expose `confirm-high-value` as a tool; only a direct user action in the UI may call it.
- Until that UI exists, explicit user consent is not proven for either step.
- There is no rate limit on previews or orders.
