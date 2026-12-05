import os
import re
from getpass import getpass

import mysql.connector
from dotenv import load_dotenv
from mysql.connector import IntegrityError
from werkzeug.security import generate_password_hash

load_dotenv()


def main():
    username = input("Admin username: ").strip()
    display_name = input("Admin display name: ").strip()
    role = input("Account role (Owner/Admin/Staff) [Staff]: ").strip().title() or "Staff"
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,80}", username):
        raise SystemExit("Use 3 to 80 letters, numbers, dots, underscores, or hyphens for the username.")
    if not display_name or len(display_name) > 120:
        raise SystemExit("Enter an admin display name up to 120 characters.")
    if role not in {"Owner", "Admin", "Staff"}:
        raise SystemExit("Choose Owner, Admin, or Staff as the account role.")

    password = getpass("Admin password (at least 12 characters): ")
    confirmation = getpass("Confirm password: ")
    if len(password) < 12:
        raise SystemExit("Choose a password with at least 12 characters.")
    if password != confirmation:
        raise SystemExit("The passwords did not match.")

    config = {
        "host": os.getenv("DB_HOST", "127.0.0.1"),
        "port": int(os.getenv("DB_PORT", "3306")),
        "user": os.getenv("DB_USER", "root"),
        "password": os.getenv("DB_PASSWORD", ""),
        "database": os.getenv("DB_NAME", "chargehub_nvc"),
        "charset": "utf8mb4",
    }

    try:
        connection = mysql.connector.connect(**config)
        cursor = connection.cursor()
        cursor.execute(
            "INSERT INTO admins (username, display_name, password_hash, role) VALUES (%s, %s, %s, %s)",
            (username, display_name, generate_password_hash(password), role),
        )
        connection.commit()
        cursor.close()
        connection.close()
    except IntegrityError:
        raise SystemExit("That admin username already exists.")
    except mysql.connector.Error as error:
        raise SystemExit(f"Could not create the admin account. Check MySQL and your .env settings.\n{error}")

    print(f"{role} account '{username}' created.")


if __name__ == "__main__":
    main()
