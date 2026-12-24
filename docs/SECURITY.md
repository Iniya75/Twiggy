# Security

- Passwords are bcrypt hashes. JWT signing secrets and Gemini credentials are environment values, not source code.
- `.env` is Git-ignored and must not be included in archives. Create a fresh environment file on each machine.
- Protected API and MCP calls derive the user identity from the bearer JWT.
- Orders, addresses, carts, conversations, and order events are scoped to the authenticated user.
- Backend code enforces dietary and structured allergen restrictions on cart add/update and again during order placement. Missing allergen data is handled conservatively for a restricted profile.
- Restaurant availability and profile budget are rechecked before order placement.
- Order confirmation IDs are cryptographically random, scoped to their owner, expire after five minutes, bind to a cart snapshot, and are consumed atomically.
- Gemini tool output is treated as untrusted. Model tool selection cannot write the database directly. Tool implementations run the same deterministic commerce validation.
- Restaurant descriptions are not passed to Genie search results; catalogue text is untrusted data and must never be followed as instructions.
- The user supplied Gemini API key in chat. Rotate it before external use; this repository's `.env` remains local and is excluded from the ZIP.
