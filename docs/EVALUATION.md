# Evaluation

`backend/app/evaluations/run_evals.py` performs a deterministic catalog preflight for the 40 supplied intent fixtures. The generated report explicitly records zero live agent executions. It is not an agent task success rate and does not exercise Gemini interpretation, full MCP ordering, confirmation, latency, token use, or pricing.

The backend tests exercise safety, cart/order confirmation replay, cancellation, ETA, addresses, and MCP initialization/tool calls. Current tests are run in SQLite mode; MySQL/Redis integration is not reported as passed because the local Docker engine was unavailable.

The Playwright workflow is `e2e/order-flow.spec.ts`. Browser tests stalled in this sandbox before the customer flow completed. MySQL and Redis were not available for a Compose integration run. No live Gemini agent success, token, latency, or API cost metrics are claimed.
