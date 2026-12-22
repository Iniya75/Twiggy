-- *_search columns are derived. source_record holds the validated source record as JSON text.
CREATE TABLE IF NOT EXISTS restaurants (
    id                   VARCHAR(8) COLLATE utf8mb4_bin PRIMARY KEY,
    name                 VARCHAR(150) NOT NULL,
    city                 VARCHAR(50)  NOT NULL,
    cuisine              VARCHAR(50)  NOT NULL,
    description          TEXT         NOT NULL,  -- untrusted text, data only
    lat                  DECIMAL(8, 5) NOT NULL,
    lng                  DECIMAL(8, 5) NOT NULL,
    rating               DECIMAL(2, 1) NOT NULL,
    open_hours           VARCHAR(11)  NOT NULL,
    is_open              BOOLEAN      NOT NULL,
    price_band           TINYINT UNSIGNED NOT NULL,
    name_search          VARCHAR(150) NOT NULL,
    city_search          VARCHAR(50)  NOT NULL,
    cuisine_search       VARCHAR(50)  NOT NULL,
    description_flagged  BOOLEAN      NOT NULL,
    source_record        MEDIUMTEXT   NOT NULL,
    INDEX idx_restaurants_search (city_search, cuisine_search, is_open),
    CHECK (rating BETWEEN 0 AND 5),
    CHECK (price_band BETWEEN 1 AND 4)
) ENGINE = InnoDB;

CREATE TABLE IF NOT EXISTS dishes (
    id             VARCHAR(8) COLLATE utf8mb4_bin PRIMARY KEY,
    restaurant_id  VARCHAR(8) COLLATE utf8mb4_bin NOT NULL,
    name           VARCHAR(150) NOT NULL,
    veg_type       ENUM('veg', 'egg', 'nonveg') NOT NULL,
    jain_friendly  BOOLEAN      NOT NULL,
    spice_level    TINYINT UNSIGNED NOT NULL,
    allergens      JSON         NOT NULL,
    price          DECIMAL(10, 2) NOT NULL,
    prep_minutes   SMALLINT UNSIGNED NOT NULL,
    rating         DECIMAL(2, 1) NOT NULL,
    name_search    VARCHAR(150) NOT NULL,
    source_record  MEDIUMTEXT   NOT NULL,
    INDEX idx_dishes_menu (restaurant_id, price),
    INDEX idx_dishes_filter (veg_type, jain_friendly, price),
    INDEX idx_dishes_name (name_search),
    FOREIGN KEY (restaurant_id) REFERENCES restaurants (id),
    CHECK (spice_level BETWEEN 0 AND 5),
    CHECK (price > 0),
    CHECK (rating BETWEEN 0 AND 5)
) ENGINE = InnoDB;

CREATE TABLE IF NOT EXISTS evaluation_intents (
    id             INT UNSIGNED PRIMARY KEY,
    request_text   TEXT       NOT NULL,
    profile        JSON       NOT NULL,
    expectations   JSON       NOT NULL,
    source_record  MEDIUMTEXT NOT NULL
) ENGINE = InnoDB;

CREATE TABLE IF NOT EXISTS dataset_imports (
    id            BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    content_hash  CHAR(64)  NOT NULL UNIQUE,
    source_format ENUM('json', 'csv') NOT NULL,
    file_hashes   JSON      NOT NULL,
    imported_at   TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE = InnoDB;
