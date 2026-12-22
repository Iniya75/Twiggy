CREATE TABLE IF NOT EXISTS carts (
    id              BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    user_id         BIGINT UNSIGNED NOT NULL,
    restaurant_id   VARCHAR(8) COLLATE utf8mb4_bin NULL,
    status          ENUM('active', 'ordered', 'abandoned') NOT NULL DEFAULT 'active',
    -- At most one active cart per user (NULLs do not collide).
    active_user_id  BIGINT UNSIGNED AS (IF(status = 'active', user_id, NULL)) VIRTUAL,
    updated_at      TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_carts_active (active_user_id),
    FOREIGN KEY (user_id) REFERENCES users (id),
    FOREIGN KEY (restaurant_id) REFERENCES restaurants (id)
) ENGINE = InnoDB;

CREATE TABLE IF NOT EXISTS cart_items (
    cart_id   BIGINT UNSIGNED NOT NULL,
    dish_id   VARCHAR(8) COLLATE utf8mb4_bin NOT NULL,
    quantity  SMALLINT UNSIGNED NOT NULL,
    PRIMARY KEY (cart_id, dish_id),
    FOREIGN KEY (cart_id) REFERENCES carts (id),
    FOREIGN KEY (dish_id) REFERENCES dishes (id),
    CHECK (quantity BETWEEN 1 AND 50)
) ENGINE = InnoDB;

CREATE TABLE IF NOT EXISTS order_confirmations (
    id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    user_id     BIGINT UNSIGNED NOT NULL,
    cart_id     BIGINT UNSIGNED NOT NULL,
    token_hash  CHAR(64) NOT NULL UNIQUE,
    cart_hash   CHAR(64) NOT NULL,  -- a changed cart invalidates the confirmation
    total       DECIMAL(10, 2) NOT NULL,
    expires_at  TIMESTAMP NOT NULL,
    used_at     TIMESTAMP NULL,
    created_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users (id),
    FOREIGN KEY (cart_id) REFERENCES carts (id)
) ENGINE = InnoDB;

CREATE TABLE IF NOT EXISTS orders (
    id               BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    user_id          BIGINT UNSIGNED NOT NULL,
    restaurant_id    VARCHAR(8) COLLATE utf8mb4_bin NOT NULL,
    confirmation_id  BIGINT UNSIGNED NOT NULL UNIQUE,  -- one order per confirmation
    status           ENUM('placed', 'preparing', 'out_for_delivery', 'delivered', 'cancelled')
                     NOT NULL DEFAULT 'placed',
    subtotal         DECIMAL(10, 2) NOT NULL,
    delivery_fee     DECIMAL(10, 2) NOT NULL DEFAULT 0,
    total            DECIMAL(10, 2) NOT NULL,
    delivery_address VARCHAR(500) NOT NULL,
    created_at       TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_orders_user (user_id, created_at),
    FOREIGN KEY (user_id) REFERENCES users (id),
    FOREIGN KEY (restaurant_id) REFERENCES restaurants (id),
    FOREIGN KEY (confirmation_id) REFERENCES order_confirmations (id),
    CHECK (subtotal >= 0 AND delivery_fee >= 0 AND total = subtotal + delivery_fee)
) ENGINE = InnoDB;

CREATE TABLE IF NOT EXISTS order_items (
    order_id    BIGINT UNSIGNED NOT NULL,
    dish_id     VARCHAR(8) COLLATE utf8mb4_bin NOT NULL,
    dish_name   VARCHAR(150) NOT NULL,     -- snapshot at order time
    unit_price  DECIMAL(10, 2) NOT NULL,   -- snapshot at order time
    quantity    SMALLINT UNSIGNED NOT NULL,
    PRIMARY KEY (order_id, dish_id),
    FOREIGN KEY (order_id) REFERENCES orders (id),
    FOREIGN KEY (dish_id) REFERENCES dishes (id),
    CHECK (quantity >= 1)
) ENGINE = InnoDB;

CREATE TABLE IF NOT EXISTS payments (
    id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    order_id    BIGINT UNSIGNED NOT NULL,
    method      ENUM('demo') NOT NULL DEFAULT 'demo',  -- no real payments
    status      ENUM('pending', 'demo_paid', 'demo_failed') NOT NULL,
    amount      DECIMAL(10, 2) NOT NULL,
    created_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (order_id) REFERENCES orders (id)
) ENGINE = InnoDB;

CREATE TABLE IF NOT EXISTS order_status_history (
    id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    order_id    BIGINT UNSIGNED NOT NULL,
    status      ENUM('placed', 'preparing', 'out_for_delivery', 'delivered', 'cancelled') NOT NULL,
    changed_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_history_order (order_id, changed_at),
    FOREIGN KEY (order_id) REFERENCES orders (id)
) ENGINE = InnoDB;
