CREATE TABLE IF NOT EXISTS admins (
    id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    username VARCHAR(80) NOT NULL,
    display_name VARCHAR(120) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    role ENUM('Owner', 'Admin', 'Staff') NOT NULL DEFAULT 'Staff',
    profile_image VARCHAR(48) NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uq_admins_username (username)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS stations (
    id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    name VARCHAR(120) NOT NULL,
    location_description VARCHAR(255) NOT NULL DEFAULT '',
    is_active TINYINT(1) NOT NULL DEFAULT 1,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uq_stations_name (name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS powerbank_models (
    id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    name VARCHAR(100) NOT NULL,
    capacity_mah INT UNSIGNED NOT NULL,
    ports VARCHAR(120) NOT NULL,
    output_watts DECIMAL(6,2) NOT NULL DEFAULT 0.00,
    description VARCHAR(1000) NOT NULL DEFAULT '',
    rental_price DECIMAL(10,2) NOT NULL DEFAULT 0.00,
    is_active TINYINT(1) NOT NULL DEFAULT 1,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY ix_powerbank_models_active (is_active)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS powerbanks (
    id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    asset_tag VARCHAR(64) NOT NULL,
    serial_number VARCHAR(100) NULL,
    model_id INT UNSIGNED NOT NULL,
    station_id INT UNSIGNED NOT NULL,
    status ENUM('available', 'borrowed', 'maintenance', 'retired') NOT NULL DEFAULT 'available',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uq_powerbanks_asset_tag (asset_tag),
    KEY ix_powerbanks_station_status (station_id, status),
    KEY ix_powerbanks_model_status (model_id, status),
    CONSTRAINT fk_powerbanks_model FOREIGN KEY (model_id)
        REFERENCES powerbank_models (id) ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_powerbanks_station FOREIGN KEY (station_id)
        REFERENCES stations (id) ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS rentals (
    id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    rental_code VARCHAR(20) NOT NULL,
    borrower_name VARCHAR(120) NOT NULL,
    borrower_phone VARCHAR(20) NOT NULL,
    borrower_id_number VARCHAR(64) NULL,
    powerbank_id INT UNSIGNED NOT NULL,
    station_id INT UNSIGNED NOT NULL,
    rental_fee DECIMAL(10,2) NOT NULL,
    hourly_rate DECIMAL(10,2) NULL,
    payment_status ENUM('unpaid', 'paid') NOT NULL DEFAULT 'unpaid',
    status ENUM('active', 'returned') NOT NULL DEFAULT 'active',
    borrowed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    picked_up_at TIMESTAMP NULL DEFAULT NULL,
    returned_at TIMESTAMP NULL DEFAULT NULL,
    returned_to_station_id INT UNSIGNED NULL,
    return_confirmed_by INT UNSIGNED NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_rentals_code (rental_code),
    KEY ix_rentals_phone_status (borrower_phone, status),
    KEY ix_rentals_borrower_id_status (borrower_id_number, status),
    KEY ix_rentals_status_borrowed (status, borrowed_at),
    CONSTRAINT fk_rentals_powerbank FOREIGN KEY (powerbank_id)
        REFERENCES powerbanks (id) ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_rentals_station FOREIGN KEY (station_id)
        REFERENCES stations (id) ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_rentals_return_station FOREIGN KEY (returned_to_station_id)
        REFERENCES stations (id) ON UPDATE CASCADE ON DELETE SET NULL,
    CONSTRAINT fk_rentals_admin FOREIGN KEY (return_confirmed_by)
        REFERENCES admins (id) ON UPDATE CASCADE ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS profile_images (
    filename VARCHAR(48) NOT NULL,
    image_data LONGBLOB NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (filename)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
