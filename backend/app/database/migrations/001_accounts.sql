CREATE TABLE IF NOT EXISTS users (
    id             BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    email          VARCHAR(254) NOT NULL UNIQUE,
    password_hash  VARCHAR(255) NOT NULL,
    created_at     TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE = InnoDB;

CREATE TABLE IF NOT EXISTS user_profiles (
    user_id    BIGINT UNSIGNED PRIMARY KEY,
    full_name  VARCHAR(100) NULL,
    phone      VARCHAR(20)  NULL,
    diet       ENUM('veg', 'egg', 'nonveg', 'jain') NULL,
    allergens  JSON         NULL,  -- NULL means not yet declared
    city       VARCHAR(50)  NULL,
    address    VARCHAR(500) NULL,
    lat        DECIMAL(8, 5) NULL,
    lng        DECIMAL(8, 5) NULL,
    FOREIGN KEY (user_id) REFERENCES users (id)
) ENGINE = InnoDB;

CREATE TABLE IF NOT EXISTS user_preferences (
    user_id     BIGINT UNSIGNED NOT NULL,
    pref_key    VARCHAR(64) NOT NULL,
    pref_value  JSON        NOT NULL,
    PRIMARY KEY (user_id, pref_key),
    FOREIGN KEY (user_id) REFERENCES users (id)
) ENGINE = InnoDB;

CREATE TABLE IF NOT EXISTS conversations (
    id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    user_id     BIGINT UNSIGNED NOT NULL,
    messages    JSON      NOT NULL,
    created_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_conversations_user (user_id, updated_at),
    FOREIGN KEY (user_id) REFERENCES users (id)
) ENGINE = InnoDB;

CREATE TABLE IF NOT EXISTS model_usage_logs (
    id               BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    user_id          BIGINT UNSIGNED NULL,
    conversation_id  BIGINT UNSIGNED NULL,
    model            VARCHAR(100) NOT NULL,
    prompt_tokens    INT UNSIGNED NULL,
    output_tokens    INT UNSIGNED NULL,
    latency_ms       INT UNSIGNED NULL,
    status           ENUM('ok', 'error') NOT NULL,
    error_code       VARCHAR(100) NULL,
    created_at       TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_usage_created (created_at),
    FOREIGN KEY (user_id) REFERENCES users (id),
    FOREIGN KEY (conversation_id) REFERENCES conversations (id)
) ENGINE = InnoDB;
