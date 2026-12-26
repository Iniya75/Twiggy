# Mandatory Requirements Audit: M1-M6

Audit date: 2026-12-26

## Evidence basis

- Live Docker Compose MySQL endpoint `127.0.0.1:3311`: refused connection.
- Standalone Windows MySQL 8 service is running and listens on configured port `3307`.
- Attempts using Compose credentials and local root credentials were rejected with MySQL authentication errors.
- Docker daemon: unavailable in this environment.
- Local SQLite fallback: `backend/twiggy.db` was inspected directly.
- Official intents: `backend/data/intents.json`, 40 fixtures.
- Live Gemini: no API key configured.
- Live agent executions: zero.

## M1 - Authentication, profile, addresses, preferences and isolation

**Executed evidence**

- JWT signup/login/me/profile/address tests pass.
- Address city and coordinate-source validation are implemented.
- Backend cart/order queries use `user_id`.
- User address, cart, confirmation and order ownership are enforced.
- 30 backend tests and 11 Playwright tests executed; the suite passed.

**Status: NOT LIVE-MYSQL COMPLETE — implementation and SQLite verification passed, but live MySQL credentials/listener verification is blocked**

## M2 - Search, menus, cart, ETA and lifecycle

**Executed evidence**

- Restaurant/dish APIs and city/diet/category filters are implemented.
- ETA uses official restaurant `lat/lng` and destination coordinates or city fallback.
- Order preview, placement, cancellation, status history, tracking and payment demo are implemented.
- 30 backend tests and 11 Playwright tests passed.

**Status: IMPLEMENTED AND TESTED IN SQLITE / MySQL live test unavailable**

## M3 - MCP tools and confirmation

**Executed evidence**

- MCP tool catalog includes search/get/menu/cart/add/update/remove/preview/confirm/track/cancel operations.
- Authentication uses the same JWT user identity.
- `place_order` and `confirm_order` require server-issued confirmation IDs.
- Replay, wrong-owner, and replay rejection tests pass.

**Status: IMPLEMENTED AND TESTED**

## M4 - Multi-turn ordering

**Executed evidence**

- Persisted conversation state and approval cards exist.
- Ambiguity handling and explicit confirmation policy helpers exist.
- Backend and Playwright approval tests pass.
- No `.env` Gemini key was available, and process environment key presence was false.
- Live Gemini and MCP agent execution was not executed.

**Status: PARTIAL — code, stubbed SDK, SSE and mocked/fixture flows pass; live Gemini and live MCP agent execution is blocked**

## M5 - Safety and prompt injection

**Executed evidence**

- Backend diet/allergen/budget checks pass.
- Restaurant descriptions are omitted from search results and classified untrusted.
- Prompt-injection detection tests pass.
- The additional confirmation policy is implemented for cart totals over ₹2,000.

**Status: IMPLEMENTED AND TESTED**

## M6 - 25 official sample intents

**Executed evidence**

- The official 40-intent deterministic catalogue preflight ran.
- It reported 40 catalogue cases and zero live agent executions.
- A live-only runner was added at `backend/app/evaluations/run_live_evals.py`.
- The live runner was executed and refused with: `missing GEMINI_API_KEY, MYSQL_HOST`.
- It does not count offline catalogue processing as live execution.

**Status: NOT COMPLETE**

## G1 - Incremental AI response streaming

- Backend implementation uses Gemini `generate_content_stream`, receives text chunks, places each chunk on an async queue, yields separate `event: token` SSE frames, and completes with `event: done`.
- FastAPI forwards those frames with `text/event-stream`.
- React reads the stream with `ReadableStream`, appends token text to the active assistant message, and progressively updates the chat bubble.
- Tool events are also forwarded through readable SSE traces.
- The Playwright suite and backend G1 test pass for progressive SSE rendering and multiple token frames.
- A live Gemini provider stream was not executed because no Gemini API key is configured.

This is separate from G3 GPS SSE, which persists and streams partner position and ETA updates.

## Overall conclusion

M1-M5 have executable implementation evidence in SQLite and Playwright. M1 live MySQL, M4 live Gemini/ADK/MCP and M6 live 25-intent execution remain incomplete because credentials and runtime services are unavailable.
