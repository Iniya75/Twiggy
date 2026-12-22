-- Bootstrap only. Tables are defined in migrations/.
-- {database} is replaced with the validated MYSQL_DATABASE name.
CREATE DATABASE IF NOT EXISTS `{database}` CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `{database}`.schema_migrations (
    name        VARCHAR(100) PRIMARY KEY,
    checksum    CHAR(64)     NOT NULL,
    applied_at  TIMESTAMP    NULL
) ENGINE = InnoDB;
