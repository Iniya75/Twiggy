# Database Schema

Database `twiggy_genie`, MySQL 8, InnoDB, utf8mb4. Source of truth: `backend/app/database/`.

| Table | Purpose | Key rules |
|---|---|---|
| users | Accounts | unique email |
| revoked_tokens | Logged-out JWTs | PK token id; expired rows pruned at logout |
| user_profiles | Diet, allergens, address, default budget | 1:1 with users; `allergens` NULL = not declared, `[]` = none |
| user_preferences | Key/value JSON | PK (user_id, pref_key) |
| conversations | Chat history | per user |
| model_usage_logs | Token and latency log | user and conversation optional |
| restaurants | Official data | PK is the source id (R001) |
| dishes | Official data | PK is the source id (D0001); FK restaurant; price DECIMAL(10,2) |
| evaluation_intents | 40 official intents | added so the evaluation can run from the database |
| dataset_imports | Import history | unique content hash |
| carts | One active cart per user | enforced by a unique generated column |
| cart_items | Cart lines | PK (cart_id, dish_id), quantity 1-50 |
| order_confirmations | Explicit order approval | hashed token, cart hash, expiry |
| orders | Placed orders | one order per confirmation; total = subtotal + fee |
| order_items | Lines with name and price snapshot | FK order, dish |
| order_status_history | Status changes | FK order |
| payments | Demo only | no real payment method |
| schema_migrations | Applied migrations | checksum protected |

## Preservation
- Source values are stored in typed columns unchanged. `source_record` keeps each validated record as JSON text.
- `name_search`, `city_search`, `cuisine_search` and `description_flagged` are derived.
- Restaurant descriptions are untrusted text. `description_flagged` marks the six known records; it is **not** an injection defence.

## Rules enforced later in services (not by the schema)
Closed restaurants take no orders; a cart holds dishes from one restaurant; allergy and diet checks.

## Indexes added in Phase 3 (`005_catalog_indexes.sql`)
| Index | Serves |
|---|---|
| `restaurants (city_search, is_open, rating)` | City, availability and rating filters |
| `dishes (restaurant_id, veg_type, jain_friendly, spice_level, price, prep_minutes)` | Dish filters and menus per restaurant; covering unless the allergen filter is used |

`EXPLAIN` on the real data shows both used as covering indexes for a filtered search.

## Migrations
Add new files as `006_name.sql`; never edit an applied one. Put each statement's `;` at the end of a line.
MySQL commits DDL immediately, so a failed migration can leave part of its changes; rerunning
resumes it and skips tables, columns and keys that already exist.

## Phase 4 (`006_checkout.sql`)
| Change | Purpose |
|---|---|
| `carts.version` | Bumped on every line change |
| `order_confirmations.cart_version, snapshot, request_budget, high_value_confirmed_at, invalidated_at` | Exact approval and its state |
| `orders.idempotency_key` | Unique per user |
| `orders.status_changed_at, eta_minutes` | Worker timing and delivery estimate |
| `accepted` added to order status enums | Full lifecycle |

The `payments` table stays unused: there is no payment integration.

## Phase 5 (`007_cart_budget.sql`)
| Change | Purpose |
|---|---|
| `carts.request_budget` | Spending limit for the current order; NULL means none stated |

