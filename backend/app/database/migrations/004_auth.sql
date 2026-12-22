-- Phase 2: 'eggetarian' replaces 'egg', a default budget, and logout revocation.
-- The enum is widened first so that no existing value is lost.
ALTER TABLE user_profiles MODIFY diet ENUM('veg', 'egg', 'nonveg', 'jain', 'eggetarian') NULL;
UPDATE user_profiles SET diet = 'eggetarian' WHERE diet = 'egg';
ALTER TABLE user_profiles MODIFY diet ENUM('veg', 'nonveg', 'jain', 'eggetarian') NULL;

CREATE TABLE IF NOT EXISTS revoked_tokens (
    jti         CHAR(32)        PRIMARY KEY,
    user_id     BIGINT UNSIGNED NOT NULL,
    expires_at  TIMESTAMP       NOT NULL,
    INDEX idx_revoked_expiry (expires_at),
    FOREIGN KEY (user_id) REFERENCES users (id)
) ENGINE = InnoDB;

ALTER TABLE user_profiles ADD COLUMN default_budget DECIMAL(10, 2) NULL;
