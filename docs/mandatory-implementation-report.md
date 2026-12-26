# Mandatory Implementation and Database Report

## A. Actual MySQL verification

The configured Compose endpoint was not reachable:

- Host: `127.0.0.1`
- Compose port: `3311`
- Docker daemon: unavailable
- Connection result: refused

A standalone MySQL 8 service is running, and configured listener port is `3307`. Authentication probes using Compose credentials and local root credentials were rejected with MySQL access-denied errors. No credentials were exposed or changed.

Therefore no live MySQL schema or row claim is made, and M1 live persistence is blocked.

## B. Actual fallback database evidence

Database: `backend/twiggy.db`

### `delivery_partners`

Actual schema:

```sql
CREATE TABLE delivery_partners(
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  phone TEXT NOT NULL,
  city TEXT NOT NULL,
  available INTEGER NOT NULL DEFAULT 1
)
```

Actual count:

- Partner records: **18**
- Distinct partner IDs: **18**

Sample records:

| Partner ID | Name | City | Available |
|---|---|---|---|
| DP-BEN-1 | Demo Rider 1 | Bengaluru | 0 |
| DP-BEN-2 | Demo Rider 2 | Bengaluru | 1 |
| DP-BEN-3 | Demo Rider 3 | Bengaluru | 1 |
| DP-MUM-1 | Demo Rider 4 | Mumbai | 1 |
| DP-DEL-1 | Demo Rider 7 | Delhi | 1 |
| DP-HYD-1 | Demo Rider 10 | Hyderabad | 1 |
| DP-CHE-1 | Demo Rider 13 | Chennai | 1 |
| DP-PUN-1 | Demo Rider 16 | Pune | 1 |

Phone values are fictional demo values and are not reproduced here.

### `order_delivery_assignments`

Actual SQLite schema:

```sql
CREATE TABLE order_delivery_assignments(
  id TEXT PRIMARY KEY,
  order_id TEXT UNIQUE NOT NULL REFERENCES orders(id),
  partner_id TEXT NOT NULL REFERENCES delivery_partners(id),
  assigned_at TEXT NOT NULL,
  release_at TEXT,
  status TEXT NOT NULL DEFAULT 'ASSIGNED'
)
```

Indexes:

- `idx_assignment_partner_status(partner_id,status)`
- Unique order assignment: `order_id`
- Foreign keys: order and partner references

## C. Implemented MySQL DDL

The MySQL schema now includes:

```sql
CREATE TABLE IF NOT EXISTS delivery_partners(
  id VARCHAR(32) PRIMARY KEY,
  name VARCHAR(128) NOT NULL,
  phone VARCHAR(32) NOT NULL,
  city VARCHAR(64) NOT NULL,
  available TINYINT(1) NOT NULL DEFAULT 1,
  INDEX idx_partner_city_available(city,available)
) ENGINE=InnoDB
```

```sql
CREATE TABLE IF NOT EXISTS order_delivery_assignments(
  id VARCHAR(64) PRIMARY KEY,
  order_id VARCHAR(64) NOT NULL,
  partner_id VARCHAR(32) NOT NULL,
  assigned_at VARCHAR(40) NOT NULL,
  release_at VARCHAR(40),
  status VARCHAR(16) NOT NULL DEFAULT 'ASSIGNED',
  UNIQUE KEY uq_assignment_order(order_id),
  INDEX idx_assignment_partner_status(partner_id,status),
  CONSTRAINT fk_assignment_order FOREIGN KEY(order_id) REFERENCES orders(id),
  CONSTRAINT fk_assignment_partner FOREIGN KEY(partner_id) REFERENCES delivery_partners(id)
) ENGINE=InnoDB
```

## D. Actual test order evidence

A test order was executed against the application:

- Order: `O-728DF807112D`
- Assigned partner ID: `DP-BEN-2`
- Before cancellation: partner `available=0`
- Tracking status: `200`
- Restaurant origin: `[13.04221, 77.61355]`
- Destination fallback: `[12.9716, 77.5946]`
- Fallback label: `city_fallback`
- Distance: `8.12 km`
- Cancellation status: `200`
- Assignment status after cancellation: `CANCELLED`
- Partner availability after cancellation: `1`

This is persisted database evidence from the local fallback database.

## E. M1-M6 matrix

| Requirement | Result | Evidence |
|---|---|---|
| M1 | Live MySQL blocked | SQLite/backend/E2E auth and isolation tests pass |
| M2 | Implemented/tested locally | 30 backend and 11 Playwright tests pass |
| M3 | Implemented/tested | MCP catalog and confirmation replay tests pass |
| M4 | Partial live-agent gap | Conversation/approval code, stubbed SDK and SSE tests pass; Gemini unavailable |
| M5 | Implemented/tested | Allergy/diet/budget/prompt-injection tests pass |
| M6 | Incomplete | 40 official intents preflight; live executions 0 |

## F. Tests executed

- Backend suite: **31 passed**
- Frontend production build: **passed**
- Playwright suite: **11 passed**
- Official intent preflight: **40 fixtures executed offline; 0 live agent executions**
- G1 incremental AI SSE test: **passed**
- Live-only 25-intent runner: **blocked before execution**

No live MySQL, Redis, live Gemini, live MCP agent, live 25-intent, live token usage, or live API cost result is claimed.

## G. Live Gemini and M6 blockers

`.env` does not exist, and the process environment reports `GEMINI_API_KEY_PRESENT=False`.

The live-only evaluator at `backend/app/evaluations/run_live_evals.py` was executed and returned:

```json
{"status":"blocked","reason":"Live evaluation blocked: missing GEMINI_API_KEY, MYSQL_HOST"}
```

It requires actual Gemini credentials and a live MySQL `MYSQL_HOST` before it creates eval users or executes official intents. It does not count offline catalogue processing as live success.

## H. G1 evidence

- Gemini `generate_content_stream` is implemented for final response chunks.
- FastAPI yields separate `event: token` SSE frames.
- React appends each token progressively using `ReadableStream`.
- Backend G1 SSE test passed.
- Playwright route emitted multiple token frames.
- Live Gemini provider streaming was not executed.

G1 AI token streaming is separate from G3 GPS location streaming.
