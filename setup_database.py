import os
import re
from pathlib import Path

import mysql.connector
from dotenv import load_dotenv

from db import DATABASE_ERROR_TYPES, connect_database, using_postgres

load_dotenv()


def admin_column_exists(cursor, database_name, column_name):
    cursor.execute(
        """
        SELECT COUNT(*)
        FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'admins'
          AND COLUMN_NAME = %s
        """,
        (database_name, column_name),
    )
    return cursor.fetchone()[0] > 0


def main():
    if using_postgres():
        try:
            connection = connect_database()
            try:
                cursor = connection.cursor()
                try:
                    schema_path = Path(__file__).parent / "database" / "schema.postgresql.sql"
                    for statement in schema_path.read_text(encoding="utf-8").split(";"):
                        statement = statement.strip()
                        if statement:
                            cursor.execute(statement)

                    cursor.execute("SELECT COUNT(*) FROM stations")
                    if cursor.fetchone()[0] == 0:
                        cursor.executemany(
                            "INSERT INTO stations (name, location_description) VALUES (%s, %s)",
                            [
                                ("ASQ Building", "NVC campus"),
                                ("RSQ Building", "NVC campus"),
                                ("NVC Gym", "NVC campus"),
                            ],
                        )
                    for table_name in ("admins", "stations", "powerbank_models", "powerbanks", "rentals"):
                        cursor.execute(
                            f"""
                            SELECT setval(
                                pg_get_serial_sequence('{table_name}', 'id'),
                                COALESCE(MAX(id), 1),
                                MAX(id) IS NOT NULL
                            )
                            FROM {table_name}
                            """
                        )
                    connection.commit()
                finally:
                    cursor.close()
            finally:
                connection.close()
        except DATABASE_ERROR_TYPES as error:
            raise SystemExit(
                "Could not set up the PostgreSQL database. Check DATABASE_URL and try again.\n"
                f"Database error: {error}"
            )

        print("PostgreSQL database is ready.")
        print("Seeded stations: ASQ Building, RSQ Building, NVC Gym.")
        print("Add powerbank models and individual units from the admin dashboard.")
        return

    database_name = os.getenv("DB_NAME", "chargehub_nvc")
    if not re.fullmatch(r"[A-Za-z0-9_]+", database_name):
        raise SystemExit("DB_NAME may contain only letters, numbers, and underscores.")

    config = {
        "host": os.getenv("DB_HOST", "127.0.0.1"),
        "port": int(os.getenv("DB_PORT", "3306")),
        "user": os.getenv("DB_USER", "root"),
        "password": os.getenv("DB_PASSWORD", ""),
        "charset": "utf8mb4",
    }

    try:
        server = mysql.connector.connect(**config)
        cursor = server.cursor()
        cursor.execute(
            f"CREATE DATABASE IF NOT EXISTS `{database_name}` "
            "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
        )
        cursor.close()
        server.close()

        config["database"] = database_name
        connection = mysql.connector.connect(**config)
        cursor = connection.cursor()
        schema_path = Path(__file__).parent / "database" / "schema.sql"
        statements = schema_path.read_text(encoding="utf-8").split(";")
        for statement in statements:
            statement = statement.strip()
            if statement:
                cursor.execute(statement)

        if not admin_column_exists(cursor, database_name, "role"):
            cursor.execute(
                """
                ALTER TABLE admins
                ADD COLUMN role ENUM('Owner', 'Admin', 'Staff') NOT NULL DEFAULT 'Admin'
                AFTER password_hash
                """
            )
            cursor.execute("SELECT id FROM admins ORDER BY id LIMIT 1")
            first_admin = cursor.fetchone()
            if first_admin:
                cursor.execute("UPDATE admins SET role = 'Owner' WHERE id = %s", (first_admin[0],))

        if not admin_column_exists(cursor, database_name, "profile_image"):
            cursor.execute(
                "ALTER TABLE admins ADD COLUMN profile_image VARCHAR(48) NULL AFTER role"
            )

        cursor.execute(
            """
            SELECT COUNT(*)
            FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'rentals'
              AND COLUMN_NAME = 'returned_to_station_id'
            """,
            (database_name,),
        )
        if cursor.fetchone()[0] == 0:
            cursor.execute(
                """
                ALTER TABLE rentals
                ADD COLUMN returned_to_station_id INT UNSIGNED NULL AFTER returned_at,
                ADD CONSTRAINT fk_rentals_return_station
                    FOREIGN KEY (returned_to_station_id)
                    REFERENCES stations (id) ON UPDATE CASCADE ON DELETE SET NULL
                """
            )

        cursor.execute(
            """
            SELECT COUNT(*)
            FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'rentals'
              AND COLUMN_NAME = 'borrower_id_number'
            """,
            (database_name,),
        )
        if cursor.fetchone()[0] == 0:
            cursor.execute(
                """
                ALTER TABLE rentals
                ADD COLUMN borrower_id_number VARCHAR(64) NULL AFTER borrower_phone
                """
            )

        cursor.execute(
            """
            SELECT COUNT(*)
            FROM information_schema.STATISTICS
            WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'rentals'
              AND INDEX_NAME = 'ix_rentals_borrower_id_status'
            """,
            (database_name,),
        )
        if cursor.fetchone()[0] == 0:
            cursor.execute(
                """
                ALTER TABLE rentals
                ADD INDEX ix_rentals_borrower_id_status (borrower_id_number, status)
                """
            )

        for column_name, migration_sql in (
            (
                "hourly_rate",
                "ALTER TABLE rentals ADD COLUMN hourly_rate DECIMAL(10,2) NULL AFTER rental_fee",
            ),
            (
                "picked_up_at",
                "ALTER TABLE rentals ADD COLUMN picked_up_at TIMESTAMP NULL DEFAULT NULL AFTER borrowed_at",
            ),
        ):
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'rentals'
                  AND COLUMN_NAME = %s
                """,
                (database_name, column_name),
            )
            if cursor.fetchone()[0] == 0:
                cursor.execute(migration_sql)

        cursor.execute("SELECT COUNT(*) FROM stations")
        if cursor.fetchone()[0] == 0:
            cursor.executemany(
                "INSERT INTO stations (name, location_description) VALUES (%s, %s)",
                [
                    ("ASQ Building", "NVC campus"),
                    ("RSQ Building", "NVC campus"),
                    ("NVC Gym", "NVC campus"),
                ],
            )
        connection.commit()
        cursor.close()
        connection.close()
    except mysql.connector.Error as error:
        raise SystemExit(
            "Could not set up the ChargeHub database. Start MySQL in the XAMPP Control Panel "
            "and check the DB settings in .env.\n"
            f"Database error: {error}"
        )

    print(f"Database '{database_name}' is ready.")
    print("Seeded stations: ASQ Building, RSQ Building, NVC Gym.")
    print("Add powerbank models and individual units from the admin dashboard.")


if __name__ == "__main__":
    main()
