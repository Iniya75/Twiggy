-- Phase 4: cart versioning, confirmation snapshots, idempotent orders and ACCEPTED status.
-- Additive: columns and one enum value are added; no data is changed.
ALTER TABLE carts ADD COLUMN version INT UNSIGNED NOT NULL DEFAULT 0;

ALTER TABLE order_confirmations
    ADD COLUMN cart_version INT UNSIGNED NOT NULL DEFAULT 0,
    ADD COLUMN snapshot JSON NULL,
    ADD COLUMN request_budget DECIMAL(10, 2) NULL,
    ADD COLUMN high_value_confirmed_at TIMESTAMP NULL,
    ADD COLUMN invalidated_at TIMESTAMP NULL;

ALTER TABLE orders
    MODIFY status ENUM('placed', 'accepted', 'preparing', 'out_for_delivery', 'delivered', 'cancelled')
        NOT NULL DEFAULT 'placed',
    ADD COLUMN idempotency_key VARCHAR(64) COLLATE utf8mb4_bin NULL,
    ADD COLUMN status_changed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    ADD COLUMN eta_minutes INT UNSIGNED NULL,
    ADD UNIQUE KEY uq_orders_idempotency (user_id, idempotency_key),
    ADD INDEX idx_orders_due (status, status_changed_at);

ALTER TABLE order_status_history
    MODIFY status ENUM('placed', 'accepted', 'preparing', 'out_for_delivery', 'delivered', 'cancelled')
        NOT NULL;
