import hmac
import io
import os
import re
import secrets
import uuid
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import wraps

from PIL import Image, ImageOps, UnidentifiedImageError
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from dotenv import load_dotenv
from flask import Flask, Response, abort, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from db import (
    DATABASE_ERROR_TYPES,
    DATABASE_INTEGRITY_ERROR_TYPES,
    connect_database,
    using_postgres,
)

load_dotenv()

MAX_PROFILE_IMAGE_BYTES = 2 * 1024 * 1024
MAX_PROFILE_IMAGE_PIXELS = 8_000_000
ROLE_PERMISSIONS = {
    role: frozenset({"edit_profile", "theme", "management", "stations", "inventory", "rentals", "sign_out"})
    for role in ("Owner", "Admin", "Staff")
}
GUEST_PERMISSIONS = frozenset({"theme", "staff_login"})


@contextmanager
def database_connection():
    connection = connect_database()
    try:
        yield connection
    finally:
        connection.close()


app = Flask(__name__)
secret_key = os.getenv("CHARGEHUB_SECRET_KEY")
if not secret_key or secret_key == "replace-this-with-a-long-random-value":
    if using_postgres():
        raise RuntimeError("CHARGEHUB_SECRET_KEY must be configured when using DATABASE_URL.")
    secret_key = secrets.token_hex(32)
app.config.update(
    SECRET_KEY=secret_key,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "false").lower() == "true",
    PROFILE_UPLOAD_FOLDER=os.path.join(app.instance_path, "profile_uploads"),
    MAX_CONTENT_LENGTH=MAX_PROFILE_IMAGE_BYTES + 128 * 1024,
)


def csrf_token():
    token = session.get("_csrf_token")
    if token is None:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


app.jinja_env.globals["csrf_token"] = csrf_token


@app.context_processor
def inject_menu_permissions():
    role = session.get("admin_role")
    return {"menu_permissions": ROLE_PERMISSIONS.get(role, GUEST_PERMISSIONS)}


@app.template_filter("money")
def format_money(value):
    return f"₱{Decimal(value):,.2f}"


@app.before_request
def protect_post_requests():
    if request.method == "POST":
        supplied = request.form.get("csrf_token", "")
        expected = session.get("_csrf_token", "")
        if not supplied or not expected or not hmac.compare_digest(supplied, expected):
            abort(400, description="The form expired or could not be verified. Reload the page and try again.")


def handle_database_error(error):
    app.logger.exception("Database operation failed")
    return render_template(
        "error.html",
        title="Database unavailable",
        message="The database could not complete this request. Check the database connection settings and try again.",
    ), 503


for database_error_type in DATABASE_ERROR_TYPES:
    app.register_error_handler(database_error_type, handle_database_error)


@app.errorhandler(400)
def handle_bad_request(error):
    return render_template(
        "error.html",
        title="Please reload the page",
        message=error.description or "This request could not be verified.",
    ), 400


@app.errorhandler(413)
def handle_upload_too_large(error):
    return render_template(
        "error.html",
        title="Image is too large",
        message="Profile pictures must be no larger than 2 MB.",
    ), 413


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "admin_id" not in session:
            return redirect(url_for("admin_login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def get_current_admin(cursor, lock=False):
    lock_clause = " FOR UPDATE" if lock else ""
    cursor.execute(
        """
        SELECT id, username, display_name, password_hash, role, profile_image
        FROM admins WHERE id = %s
        """ + lock_clause,
        (session["admin_id"],),
    )
    return cursor.fetchone()


def save_profile_image(upload):
    contents = upload.stream.read(MAX_PROFILE_IMAGE_BYTES + 1)
    if not contents:
        raise ValueError("Choose an image file to upload.")
    if len(contents) > MAX_PROFILE_IMAGE_BYTES:
        raise ValueError("Profile pictures must be no larger than 2 MB.")

    try:
        with Image.open(io.BytesIO(contents)) as image:
            if image.format not in {"JPEG", "PNG", "WEBP"}:
                raise ValueError("Choose a JPEG, PNG, or WebP image.")
            if image.width * image.height > MAX_PROFILE_IMAGE_PIXELS:
                raise ValueError("The image dimensions are too large. Choose a smaller picture.")
            image.verify()

        with Image.open(io.BytesIO(contents)) as image:
            image = ImageOps.exif_transpose(image)
            image.thumbnail((512, 512))
            mode = "RGBA" if "A" in image.getbands() or "transparency" in image.info else "RGB"
            output = io.BytesIO()
            image.convert(mode).save(output, format="WEBP", quality=85, method=6)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise ValueError("Choose a valid JPEG, PNG, or WebP image.") from error

    filename = f"{uuid.uuid4().hex}.webp"
    return filename, output.getvalue()


def remove_legacy_profile_image(filename):
    if not filename or not re.fullmatch(r"[a-f0-9]{32}\.webp", filename):
        return
    try:
        os.remove(os.path.join(app.config["PROFILE_UPLOAD_FOLDER"], filename))
    except FileNotFoundError:
        pass
    except OSError:
        app.logger.exception("Could not remove an old profile image.")


def get_profile_image_data(filename):
    with database_connection() as connection:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            "SELECT image_data FROM profile_images WHERE filename = %s",
            (filename,),
        )
        image = cursor.fetchone()
        cursor.close()

    if image:
        return bytes(image["image_data"])

    try:
        with open(os.path.join(app.config["PROFILE_UPLOAD_FOLDER"], filename), "rb") as image_file:
            return image_file.read()
    except FileNotFoundError:
        return None


def elapsed_minutes_sql():
    if using_postgres():
        return (
            "FLOOR(EXTRACT(EPOCH FROM (CURRENT_TIMESTAMP - r.picked_up_at)) "
            "/ 60)::INTEGER AS elapsed_minutes"
        )
    return "TIMESTAMPDIFF(MINUTE, r.picked_up_at, CURRENT_TIMESTAMP) AS elapsed_minutes"


def valid_id(value):
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def normalize_phone(value):
    return re.sub(r"\D", "", value or "")


def valid_money(value):
    try:
        amount = Decimal(value)
    except (InvalidOperation, TypeError):
        return None
    if not amount.is_finite() or amount < 0 or amount > Decimal("999999.99"):
        return None
    return amount.quantize(Decimal("0.01"))


def calculate_hourly_fee(hourly_rate, elapsed_minutes):
    minutes = max(0, int(elapsed_minutes or 0))
    amount = Decimal(str(hourly_rate)) * Decimal(minutes) / Decimal(60)
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def get_home_data(connection):
    cursor = connection.cursor(dictionary=True)
    cursor.execute(
        """
        SELECT id, name, location_description
        FROM stations
        WHERE is_active = 1
        ORDER BY id
        """
    )
    stations = cursor.fetchall()

    cursor.execute(
        """
        SELECT m.id, m.name, m.capacity_mah, m.ports, m.output_watts,
               m.description, m.rental_price, s.id AS station_id,
               s.name AS station_name,
               SUM(CASE WHEN p.status = 'available' THEN 1 ELSE 0 END) AS available_count,
               SUM(CASE WHEN p.status = 'borrowed' THEN 1 ELSE 0 END) AS rented_count
        FROM powerbank_models AS m
        JOIN powerbanks AS p
          ON p.model_id = m.id AND p.status IN ('available', 'borrowed')
        JOIN stations AS s
          ON s.id = p.station_id AND s.is_active = 1
        WHERE m.is_active = 1
        GROUP BY m.id, m.name, m.capacity_mah, m.ports, m.output_watts,
                 m.description, m.rental_price, s.id, s.name
        ORDER BY s.id, m.name
        """
    )
    models = cursor.fetchall()

    cursor.execute(
        """
        SELECT s.id, s.name, s.location_description,
               COUNT(CASE WHEN m.is_active = 1 THEN p.id END) AS available_count
        FROM stations AS s
        LEFT JOIN powerbanks AS p
          ON p.station_id = s.id AND p.status = 'available'
        LEFT JOIN powerbank_models AS m ON m.id = p.model_id
        WHERE s.is_active = 1
        GROUP BY s.id, s.name, s.location_description
        ORDER BY s.id
        """
    )
    station_inventory = cursor.fetchall()
    cursor.close()
    return stations, models, station_inventory


@app.get("/")
def home():
    with database_connection() as connection:
        stations, models, station_inventory = get_home_data(connection)
    return render_template(
        "index.html",
        stations=stations,
        models=models,
        station_inventory=station_inventory,
        has_available_powerbanks=any(model["available_count"] > 0 for model in models),
    )


@app.post("/borrow")
def borrow_powerbank():
    borrower_name = " ".join(request.form.get("borrower_name", "").split())
    borrower_id_number = " ".join(request.form.get("borrower_id_number", "").split()).upper()
    borrower_phone = request.form.get("borrower_phone", "").strip()
    phone_digits = normalize_phone(borrower_phone)
    station_id = valid_id(request.form.get("station_id"))
    model_id = valid_id(request.form.get("model_id"))

    if not borrower_name or len(borrower_name) > 120:
        flash("Enter your full name (up to 120 characters).", "error")
        return redirect(url_for("home"))
    if not borrower_id_number or len(borrower_id_number) > 64:
        flash("Enter your NVC student or school staff ID number (up to 64 characters).", "error")
        return redirect(url_for("home"))
    if len(phone_digits) < 10 or len(phone_digits) > 13:
        flash("Enter a valid contact number with 10 to 13 digits.", "error")
        return redirect(url_for("home"))
    if not station_id or not model_id:
        flash("Choose an active station and an available powerbank model.", "error")
        return redirect(url_for("home"))

    with database_connection() as connection:
        connection.start_transaction()
        cursor = connection.cursor(dictionary=True)
        try:
            cursor.execute(
                """
                SELECT id
                FROM rentals
                WHERE (borrower_phone = %s OR borrower_id_number = %s)
                  AND status = 'active'
                LIMIT 1
                FOR UPDATE
                """,
                (phone_digits, borrower_id_number),
            )
            if cursor.fetchone():
                connection.rollback()
                flash("This NVC ID or contact number already has an active rental. Return it before borrowing again.", "error")
                return redirect(url_for("home"))

            cursor.execute(
                """
                SELECT p.id, p.asset_tag, m.rental_price, s.name AS station_name
                FROM powerbanks AS p
                JOIN powerbank_models AS m ON m.id = p.model_id AND m.is_active = 1
                JOIN stations AS s ON s.id = p.station_id AND s.is_active = 1
                WHERE p.station_id = %s AND p.model_id = %s AND p.status = 'available'
                ORDER BY p.id
                LIMIT 1
                FOR UPDATE
                """,
                (station_id, model_id),
            )
            powerbank = cursor.fetchone()
            if not powerbank:
                connection.rollback()
                flash("That model is no longer available at the selected station. Please choose another.", "error")
                return redirect(url_for("home"))

            rental_code = f"NVC-{secrets.token_hex(4).upper()}"
            cursor.execute(
                "UPDATE powerbanks SET status = 'borrowed' WHERE id = %s",
                (powerbank["id"],),
            )
            cursor.execute(
                """
                INSERT INTO rentals
                    (rental_code, borrower_name, borrower_phone, borrower_id_number, powerbank_id,
                     station_id, hourly_rate, rental_fee, payment_status, status)
                VALUES (%s, %s, %s, %s, %s, %s, %s, 0, 'unpaid', 'active')
                """,
                (
                    rental_code,
                    borrower_name,
                    phone_digits,
                    borrower_id_number,
                    powerbank["id"],
                    station_id,
                    powerbank["rental_price"],
                ),
            )
            connection.commit()
        except DATABASE_ERROR_TYPES:
            connection.rollback()
            raise
        finally:
            cursor.close()

    return render_template(
        "borrow_confirmation.html",
        rental_code=rental_code,
        borrower_name=borrower_name,
        station_name=powerbank["station_name"],
        asset_tag=powerbank["asset_tag"],
        hourly_rate=powerbank["rental_price"],
    )


@app.get("/admin/login")
def admin_login():
    if session.get("admin_id"):
        return redirect(url_for("admin_dashboard"))
    return render_template("admin_login.html")


@app.post("/admin/login")
def admin_login_post():
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    with database_connection() as connection:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT id, username, display_name, password_hash, role, profile_image
            FROM admins WHERE username = %s
            """,
            (username,),
        )
        admin = cursor.fetchone()
        cursor.close()

    if not admin or not check_password_hash(admin["password_hash"], password):
        flash("The username or password was not correct.", "error")
        return render_template("admin_login.html"), 401

    session.clear()
    session["admin_id"] = admin["id"]
    session["admin_name"] = admin["display_name"]
    session["admin_role"] = admin["role"]
    session["admin_profile_image"] = admin["profile_image"]
    flash(f"Welcome, {admin['display_name']}.", "success")
    return redirect(url_for("admin_dashboard"))


@app.post("/admin/logout")
@admin_required
def admin_logout():
    session.clear()
    flash("You have been signed out.", "success")
    return redirect(url_for("home"))


@app.get("/admin/profile")
@admin_required
def admin_profile():
    with database_connection() as connection:
        cursor = connection.cursor(dictionary=True)
        admin = get_current_admin(cursor)
        cursor.close()

    if not admin:
        session.clear()
        flash("Your staff account could not be found. Please sign in again.", "error")
        return redirect(url_for("admin_login"))

    return render_template(
        "admin_profile.html",
        profile={
            "username": admin["username"],
            "display_name": admin["display_name"],
            "role": admin["role"],
            "profile_image": admin["profile_image"],
        },
    )


@app.get("/profile-images/<string:filename>")
@admin_required
def profile_image(filename):
    if not re.fullmatch(r"[a-f0-9]{32}\.webp", filename):
        abort(404)
    image_data = get_profile_image_data(filename)
    if image_data is None:
        abort(404)
    response = Response(image_data, mimetype="image/webp")
    response.headers["Cache-Control"] = "private, no-store"
    return response


@app.get("/public-profile-image")
def public_profile_image():
    with database_connection() as connection:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT profile_image
            FROM admins
            WHERE role = 'Owner'
            ORDER BY id
            LIMIT 1
            """
        )
        owner = cursor.fetchone()
        cursor.close()

    filename = owner["profile_image"] if owner else None
    if not filename:
        return redirect(url_for("static", filename="profile-placeholder.svg"))
    if not re.fullmatch(r"[a-f0-9]{32}\.webp", filename):
        abort(404)

    image_data = get_profile_image_data(filename)
    if image_data is None:
        abort(404)
    response = Response(image_data, mimetype="image/webp")
    response.headers["Cache-Control"] = "public, max-age=0, must-revalidate"
    return response


@app.post("/admin/profile/update")
@admin_required
def update_admin_profile():
    username = request.form.get("username", "").strip()
    display_name = request.form.get("display_name", "").strip()
    current_password = request.form.get("current_password", "")

    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,80}", username):
        flash("Use 3 to 80 letters, numbers, dots, underscores, or hyphens for the username.", "error")
        return redirect(url_for("admin_profile"))
    if not display_name or len(display_name) > 120:
        flash("Enter a display name up to 120 characters.", "error")
        return redirect(url_for("admin_profile"))
    if not current_password:
        flash("Enter your current password to save profile changes.", "error")
        return redirect(url_for("admin_profile"))

    upload = request.files.get("profile_image")
    new_image_filename = None
    new_image_data = None
    if upload and upload.filename:
        try:
            new_image_filename, new_image_data = save_profile_image(upload)
        except ValueError as error:
            flash(str(error), "error")
            return redirect(url_for("admin_profile"))

    profile_saved = False
    old_image_filename = None
    with database_connection() as connection:
        connection.start_transaction()
        cursor = connection.cursor(dictionary=True)
        try:
            admin = get_current_admin(cursor, lock=True)
            if not admin:
                connection.rollback()
                session.clear()
                flash("Your staff account could not be found. Please sign in again.", "error")
                return redirect(url_for("admin_login"))
            if not check_password_hash(admin["password_hash"], current_password):
                connection.rollback()
                flash("Your current password was not correct.", "error")
                return redirect(url_for("admin_profile"))

            old_image_filename = admin["profile_image"]
            profile_image_filename = new_image_filename or old_image_filename
            try:
                if new_image_filename:
                    cursor.execute(
                        "INSERT INTO profile_images (filename, image_data) VALUES (%s, %s)",
                        (new_image_filename, new_image_data),
                    )
                cursor.execute(
                    """
                    UPDATE admins
                    SET username = %s, display_name = %s, profile_image = %s
                    WHERE id = %s
                    """,
                    (username, display_name, profile_image_filename, session["admin_id"]),
                )
                if new_image_filename and old_image_filename:
                    cursor.execute(
                        "DELETE FROM profile_images WHERE filename = %s",
                        (old_image_filename,),
                    )
                connection.commit()
            except DATABASE_INTEGRITY_ERROR_TYPES:
                connection.rollback()
                flash("That username is already in use.", "error")
            else:
                profile_saved = True
                session["admin_name"] = display_name
                session["admin_profile_image"] = profile_image_filename
                flash("Your staff profile was updated.", "success")
        finally:
            cursor.close()

    if profile_saved and new_image_filename and old_image_filename:
        remove_legacy_profile_image(old_image_filename)
    return redirect(url_for("admin_profile"))


@app.post("/admin/profile/password")
@admin_required
def change_admin_password():
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    if len(new_password) < 12:
        flash("Choose a new password with at least 12 characters.", "error")
        return redirect(url_for("admin_profile"))
    if new_password != confirm_password:
        flash("The new password and confirmation did not match.", "error")
        return redirect(url_for("admin_profile"))
    if not current_password:
        flash("Enter your current password to change it.", "error")
        return redirect(url_for("admin_profile"))

    with database_connection() as connection:
        connection.start_transaction()
        cursor = connection.cursor(dictionary=True)
        try:
            admin = get_current_admin(cursor, lock=True)
            if not admin:
                connection.rollback()
                session.clear()
                flash("Your staff account could not be found. Please sign in again.", "error")
                return redirect(url_for("admin_login"))
            if not check_password_hash(admin["password_hash"], current_password):
                connection.rollback()
                flash("Your current password was not correct.", "error")
                return redirect(url_for("admin_profile"))

            cursor.execute(
                "UPDATE admins SET password_hash = %s WHERE id = %s",
                (generate_password_hash(new_password), session["admin_id"]),
            )
            connection.commit()
            flash("Your password was changed.", "success")
        finally:
            cursor.close()
    return redirect(url_for("admin_profile"))


def get_admin_data(connection):
    cursor = connection.cursor(dictionary=True)
    cursor.execute(
        """
        SELECT s.id, s.name, s.location_description, s.is_active,
               COALESCE(p.available_count, 0) AS available_count,
               COALESCE(p.unit_count, 0) AS unit_count,
               (SELECT COUNT(*) FROM rentals AS r
                WHERE r.station_id = s.id OR r.returned_to_station_id = s.id) AS rental_count
        FROM stations AS s
        LEFT JOIN (
            SELECT p.station_id,
                   COUNT(CASE WHEN p.status = 'available' AND m.is_active = 1 THEN 1 END) AS available_count,
                   COUNT(*) AS unit_count
            FROM powerbanks AS p
            JOIN powerbank_models AS m ON m.id = p.model_id
            GROUP BY p.station_id
        ) AS p ON p.station_id = s.id
        ORDER BY s.id
        """
    )
    stations = cursor.fetchall()
    cursor.execute(
        """
        SELECT p.id, p.asset_tag, p.serial_number, p.status,
               m.id AS model_id, m.name AS model_name, m.capacity_mah,
               m.ports, m.output_watts, m.description, m.rental_price,
               m.is_active AS model_is_active,
               s.id AS station_id, s.name AS station_name,
               (SELECT COUNT(*) FROM rentals AS r WHERE r.powerbank_id = p.id) AS rental_count
        FROM powerbanks AS p
        JOIN powerbank_models AS m ON m.id = p.model_id
        JOIN stations AS s ON s.id = p.station_id
        ORDER BY p.asset_tag
        """
    )
    powerbanks = cursor.fetchall()
    cursor.execute(
        f"""
        SELECT r.id, r.rental_code, r.borrower_name, r.borrower_phone,
               r.borrower_id_number, r.hourly_rate, r.picked_up_at,
               {elapsed_minutes_sql()},
               r.rental_fee, r.payment_status, r.status, r.borrowed_at,
               r.returned_at, r.station_id, r.returned_to_station_id,
               p.asset_tag, m.name AS model_name,
               s.name AS station_name, return_station.name AS return_station_name,
               a.display_name AS staff_name
        FROM rentals AS r
        JOIN powerbanks AS p ON p.id = r.powerbank_id
        JOIN powerbank_models AS m ON m.id = p.model_id
        JOIN stations AS s ON s.id = r.station_id
        LEFT JOIN stations AS return_station ON return_station.id = r.returned_to_station_id
        LEFT JOIN admins AS a ON a.id = r.return_confirmed_by
        ORDER BY (r.status = 'active') DESC, r.borrowed_at DESC
        LIMIT 150
        """
    )
    rentals = cursor.fetchall()
    for rental in rentals:
        if rental["hourly_rate"] is None:
            rental["current_fee"] = rental["rental_fee"]
        elif rental["status"] == "active" and rental["picked_up_at"] is None:
            rental["current_fee"] = Decimal("0.00")
        elif rental["status"] == "active":
            rental["current_fee"] = calculate_hourly_fee(
                rental["hourly_rate"], rental["elapsed_minutes"]
            )
        else:
            rental["current_fee"] = rental["rental_fee"]
    cursor.execute(
        """
        SELECT COUNT(*) AS active_count
        FROM rentals
        WHERE status = 'active' AND (hourly_rate IS NULL OR picked_up_at IS NOT NULL)
        """
    )
    active_rentals = cursor.fetchone()["active_count"]
    cursor.execute(
        """
        SELECT COUNT(*) AS available_count
        FROM powerbanks AS p
        JOIN powerbank_models AS m ON m.id = p.model_id AND m.is_active = 1
        JOIN stations AS s ON s.id = p.station_id AND s.is_active = 1
        WHERE p.status = 'available'
        """
    )
    available_count = cursor.fetchone()["available_count"]
    totals = {
        "stations": len([station for station in stations if station["is_active"]]),
        "units": sum(station["unit_count"] for station in stations),
        "available": available_count,
        "active_rentals": active_rentals,
    }
    cursor.close()
    return stations, powerbanks, rentals, totals


@app.get("/admin")
@admin_required
def admin_dashboard():
    with database_connection() as connection:
        stations, powerbanks, rentals, totals = get_admin_data(connection)
    return render_template(
        "admin_dashboard.html",
        stations=stations,
        powerbanks=powerbanks,
        rentals=rentals,
        totals=totals,
    )


@app.post("/admin/stations/save")
@admin_required
def save_station():
    station_id_raw = request.form.get("station_id", "").strip()
    station_id = valid_id(station_id_raw)
    name = request.form.get("name", "").strip()
    location_description = request.form.get("location_description", "").strip()
    if (
        (station_id_raw and not station_id)
        or not name or len(name) > 120 or len(location_description) > 255
    ):
        flash("Enter a station name (up to 120 characters) and a location description (up to 255 characters).", "error")
        return redirect(url_for("admin_dashboard") + "#stations")

    with database_connection() as connection:
        cursor = connection.cursor()
        try:
            if station_id:
                cursor.execute("SELECT id FROM stations WHERE id = %s", (station_id,))
                if not cursor.fetchone():
                    flash("The station was not found.", "error")
                else:
                    cursor.execute(
                        "UPDATE stations SET name = %s, location_description = %s WHERE id = %s",
                        (name, location_description, station_id),
                    )
                    connection.commit()
                    flash("Station details saved.", "success")
            else:
                cursor.execute(
                    "INSERT INTO stations (name, location_description) VALUES (%s, %s)",
                    (name, location_description),
                )
                flash("Station added.", "success")
            connection.commit()
        except DATABASE_INTEGRITY_ERROR_TYPES:
            connection.rollback()
            flash("A station with that name already exists.", "error")
        finally:
            cursor.close()
    return redirect(url_for("admin_dashboard") + "#stations")


@app.post("/admin/stations/<int:station_id>/delete")
@admin_required
def delete_station(station_id):
    with database_connection() as connection:
        connection.start_transaction()
        cursor = connection.cursor()
        cursor.execute("SELECT id FROM stations WHERE id = %s FOR UPDATE", (station_id,))
        if not cursor.fetchone():
            connection.rollback()
            flash("Station not found.", "error")
        else:
            cursor.execute("SELECT COUNT(*) FROM powerbanks WHERE station_id = %s", (station_id,))
            unit_count = cursor.fetchone()[0]
            cursor.execute(
                "SELECT COUNT(*) FROM rentals WHERE station_id = %s OR returned_to_station_id = %s",
                (station_id, station_id),
            )
            rental_count = cursor.fetchone()[0]
            if unit_count or rental_count:
                connection.rollback()
                flash("This station has inventory or rental history. Deactivate it instead to preserve records.", "error")
            else:
                cursor.execute("DELETE FROM stations WHERE id = %s", (station_id,))
                connection.commit()
                flash("Station deleted.", "success")
        cursor.close()
    return redirect(url_for("admin_dashboard") + "#stations")


@app.post("/admin/stations/<int:station_id>/toggle")
@admin_required
def toggle_station(station_id):
    with database_connection() as connection:
        cursor = connection.cursor()
        cursor.execute(
            "UPDATE stations SET is_active = CASE WHEN is_active = 1 THEN 0 ELSE 1 END WHERE id = %s",
            (station_id,),
        )
        connection.commit()
        flash("Station availability updated." if cursor.rowcount else "Station not found.", "success" if cursor.rowcount else "error")
        cursor.close()
    return redirect(url_for("admin_dashboard") + "#stations")


@app.post("/admin/stations/<int:station_id>/transfer")
@admin_required
def transfer_station_powerbanks(station_id):
    destination_station_id = valid_id(request.form.get("destination_station_id"))
    if not destination_station_id or destination_station_id == station_id:
        flash("Choose another active station as the destination.", "error")
        return redirect(url_for("admin_dashboard") + "#stations")

    with database_connection() as connection:
        connection.start_transaction()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT id, name, is_active FROM stations
            WHERE id IN (%s, %s)
            ORDER BY id
            FOR UPDATE
            """,
            (station_id, destination_station_id),
        )
        stations_by_id = {station["id"]: station for station in cursor.fetchall()}
        source = stations_by_id.get(station_id)
        destination = stations_by_id.get(destination_station_id)

        if not source or not destination:
            connection.rollback()
            flash("The source or destination station could not be found.", "error")
        elif not destination["is_active"]:
            connection.rollback()
            flash("Choose an active destination station.", "error")
        else:
            cursor.execute(
                "SELECT id, status FROM powerbanks WHERE station_id = %s FOR UPDATE",
                (station_id,),
            )
            units = cursor.fetchall()
            borrowed_count = sum(unit["status"] == "borrowed" for unit in units)
            cursor.execute(
                """
                UPDATE powerbanks SET station_id = %s
                WHERE station_id = %s AND status <> 'borrowed'
                """,
                (destination_station_id, station_id),
            )
            transferred_count = cursor.rowcount

            if transferred_count:
                connection.commit()
                unit_label = "powerbank" if transferred_count == 1 else "powerbanks"
                message = (
                    f"Transferred {transferred_count} {unit_label} from {source['name']} "
                    f"to {destination['name']}."
                )
                if borrowed_count:
                    borrowed_label = "unit" if borrowed_count == 1 else "units"
                    message += (
                        f" {borrowed_count} borrowed {borrowed_label} stayed at "
                        f"{source['name']} until returned."
                    )
                flash(message, "success")
            else:
                connection.rollback()
                if borrowed_count:
                    flash(
                        f"No powerbanks were transferred because all units at {source['name']} "
                        "are currently borrowed. Transfer them after they are returned.",
                        "error",
                    )
                else:
                    flash(f"There are no powerbanks at {source['name']} to transfer.", "error")
        cursor.close()
    return redirect(url_for("admin_dashboard") + "#stations")


@app.post("/admin/models/save")
@admin_required
def save_model():
    model_id_raw = request.form.get("model_id", "").strip()
    model_id = valid_id(model_id_raw)
    name = request.form.get("name", "").strip()
    ports = request.form.get("ports", "").strip()
    description = request.form.get("description", "").strip()
    capacity = valid_id(request.form.get("capacity_mah"))
    output_watts = valid_money(request.form.get("output_watts", "0"))
    rental_price = valid_money(request.form.get("rental_price"))

    if (
        not model_id
        or not name or len(name) > 100 or not capacity or capacity > 100000
        or not ports or len(ports) > 120 or len(description) > 1000
        or output_watts is None or output_watts > Decimal("9999.99")
        or rental_price is None
    ):
        flash("Check the model details, capacity, output, and non-negative hourly rate.", "error")
        return redirect(url_for("admin_dashboard") + "#inventory")

    with database_connection() as connection:
        cursor = connection.cursor()
        values = (name, capacity, ports, output_watts, description, rental_price)
        try:
            cursor.execute("SELECT id FROM powerbank_models WHERE id = %s", (model_id,))
            if not cursor.fetchone():
                flash("Powerbank model not found.", "error")
            else:
                cursor.execute(
                    """
                    UPDATE powerbank_models
                    SET name = %s, capacity_mah = %s, ports = %s,
                        output_watts = %s, description = %s, rental_price = %s
                    WHERE id = %s
                    """,
                    values + (model_id,),
                )
                connection.commit()
                flash("Powerbank model and hourly rate saved.", "success")
        except DATABASE_INTEGRITY_ERROR_TYPES:
            connection.rollback()
            flash("The model could not be saved because its data conflicts with an existing record.", "error")
        finally:
            cursor.close()
    return redirect(url_for("admin_dashboard") + "#inventory")


@app.post("/admin/models/<int:model_id>/toggle")
@admin_required
def toggle_model(model_id):
    with database_connection() as connection:
        cursor = connection.cursor()
        cursor.execute(
            "UPDATE powerbank_models SET is_active = CASE WHEN is_active = 1 THEN 0 ELSE 1 END WHERE id = %s",
            (model_id,),
        )
        connection.commit()
        flash("Powerbank model availability updated." if cursor.rowcount else "Powerbank model not found.", "success" if cursor.rowcount else "error")
        cursor.close()
    return redirect(url_for("admin_dashboard") + "#inventory")


@app.post("/admin/powerbanks/save")
@admin_required
def save_powerbank():
    asset_tag = request.form.get("asset_tag", "").strip()
    serial_number = request.form.get("serial_number", "").strip()
    model_name = request.form.get("model_name", "").strip()
    ports = request.form.get("ports", "").strip()
    description = request.form.get("description", "").strip()
    capacity = valid_id(request.form.get("capacity_mah"))
    output_watts = valid_money(request.form.get("output_watts", "0"))
    rental_price = valid_money(request.form.get("rental_price"))
    station_id = valid_id(request.form.get("station_id"))
    if (
        not asset_tag or len(asset_tag) > 64 or len(serial_number) > 100
        or not model_name or len(model_name) > 100
        or not capacity or capacity > 100000
        or not ports or len(ports) > 120 or len(description) > 1000
        or output_watts is None or output_watts > Decimal("9999.99")
        or rental_price is None or not station_id
    ):
        flash("Enter valid model details, an asset tag, and a station.", "error")
        return redirect(url_for("admin_dashboard") + "#inventory")

    with database_connection() as connection:
        connection.start_transaction()
        cursor = connection.cursor()
        cursor.execute(
            """
            SELECT id FROM stations
            WHERE id = %s AND is_active = 1
            FOR UPDATE
            """,
            (station_id,),
        )
        if not cursor.fetchone():
            connection.rollback()
            cursor.close()
            flash("Choose an active station.", "error")
            return redirect(url_for("admin_dashboard") + "#inventory")
        try:
            model_values = (model_name, capacity, ports, output_watts, description, rental_price)
            if using_postgres():
                cursor.execute(
                    """
                    INSERT INTO powerbank_models
                        (name, capacity_mah, ports, output_watts, description, rental_price)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    model_values,
                )
                model_id = cursor.fetchone()[0]
            else:
                cursor.execute(
                    """
                    INSERT INTO powerbank_models
                        (name, capacity_mah, ports, output_watts, description, rental_price)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    model_values,
                )
                model_id = cursor.lastrowid
            cursor.execute(
                """
                INSERT INTO powerbanks (asset_tag, serial_number, model_id, station_id)
                VALUES (%s, %s, %s, %s)
                """,
                (asset_tag, serial_number or None, model_id, station_id),
            )
            connection.commit()
            flash("Powerbank and model added to station inventory.", "success")
        except DATABASE_INTEGRITY_ERROR_TYPES:
            connection.rollback()
            flash("That asset tag is already in use.", "error")
        finally:
            cursor.close()
    return redirect(url_for("admin_dashboard") + "#inventory")


@app.post("/admin/powerbanks/<int:powerbank_id>/save")
@admin_required
def update_powerbank(powerbank_id):
    station_id = valid_id(request.form.get("station_id"))
    serial_number = request.form.get("serial_number", "").strip()
    new_status = request.form.get("status", "")
    if not station_id or len(serial_number) > 100 or new_status not in {"available", "maintenance", "retired"}:
        flash("Check the station, serial number, and inventory status.", "error")
        return redirect(url_for("admin_dashboard") + "#inventory")

    with database_connection() as connection:
        cursor = connection.cursor()
        cursor.execute(
            "SELECT id FROM stations WHERE id = %s AND is_active = 1",
            (station_id,),
        )
        if not cursor.fetchone():
            flash("Choose an active station.", "error")
            cursor.close()
            return redirect(url_for("admin_dashboard") + "#inventory")
        cursor.execute("SELECT status FROM powerbanks WHERE id = %s FOR UPDATE", (powerbank_id,))
        powerbank = cursor.fetchone()
        if not powerbank:
            flash("Powerbank not found.", "error")
        elif powerbank[0] == "borrowed":
            flash("A borrowed powerbank cannot be edited until its return is confirmed.", "error")
        else:
            cursor.execute(
                "UPDATE powerbanks SET station_id = %s, serial_number = %s, status = %s WHERE id = %s",
                (station_id, serial_number or None, new_status, powerbank_id),
            )
            connection.commit()
            flash("Powerbank inventory details saved.", "success")
        cursor.close()
    return redirect(url_for("admin_dashboard") + "#inventory")


@app.post("/admin/powerbanks/<int:powerbank_id>/transfer")
@admin_required
def transfer_powerbank(powerbank_id):
    destination_station_id = valid_id(request.form.get("destination_station_id"))
    if not destination_station_id:
        flash("Choose an active destination station.", "error")
        return redirect(url_for("admin_dashboard") + "#inventory")

    with database_connection() as connection:
        connection.start_transaction()
        cursor = connection.cursor(dictionary=True)
        cursor.execute("SELECT station_id FROM powerbanks WHERE id = %s", (powerbank_id,))
        initial_unit = cursor.fetchone()
        if not initial_unit:
            connection.rollback()
            flash("Powerbank not found.", "error")
        else:
            source_station_id = initial_unit["station_id"]
            cursor.execute(
                """
                SELECT id, name, is_active FROM stations
                WHERE id IN (%s, %s)
                ORDER BY id
                FOR UPDATE
                """,
                (source_station_id, destination_station_id),
            )
            stations_by_id = {station["id"]: station for station in cursor.fetchall()}
            source = stations_by_id.get(source_station_id)
            destination = stations_by_id.get(destination_station_id)

            if not source or not destination:
                connection.rollback()
                flash("The source or destination station could not be found.", "error")
            elif not destination["is_active"]:
                connection.rollback()
                flash("Choose an active destination station.", "error")
            else:
                cursor.execute(
                    "SELECT id, station_id, status, asset_tag FROM powerbanks WHERE id = %s FOR UPDATE",
                    (powerbank_id,),
                )
                unit = cursor.fetchone()
                if not unit:
                    connection.rollback()
                    flash("Powerbank not found.", "error")
                elif unit["station_id"] != source_station_id:
                    connection.rollback()
                    flash("This powerbank's station changed. Reload the page and try again.", "error")
                elif unit["status"] == "borrowed":
                    connection.rollback()
                    flash("A borrowed powerbank cannot be transferred until its return is confirmed.", "error")
                elif source_station_id == destination_station_id:
                    connection.rollback()
                    flash("Choose a different destination station.", "error")
                else:
                    cursor.execute(
                        "UPDATE powerbanks SET station_id = %s WHERE id = %s",
                        (destination_station_id, powerbank_id),
                    )
                    connection.commit()
                    flash(
                        f"{unit['asset_tag']} transferred to {destination['name']}. Rental history was preserved.",
                        "success",
                    )
        cursor.close()
    return redirect(url_for("admin_dashboard") + "#inventory")


@app.post("/admin/powerbanks/<int:powerbank_id>/delete")
@admin_required
def delete_powerbank(powerbank_id):
    with database_connection() as connection:
        connection.start_transaction()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            "SELECT id, status FROM powerbanks WHERE id = %s FOR UPDATE",
            (powerbank_id,),
        )
        powerbank = cursor.fetchone()
        if not powerbank:
            connection.rollback()
            flash("Powerbank not found.", "error")
        else:
            cursor.execute("SELECT COUNT(*) AS rental_count FROM rentals WHERE powerbank_id = %s", (powerbank_id,))
            rental_count = cursor.fetchone()["rental_count"]
            if powerbank["status"] == "borrowed" or rental_count:
                connection.rollback()
                flash("This unit is borrowed or has rental history. Retire it instead to preserve records.", "error")
            else:
                cursor.execute("DELETE FROM powerbanks WHERE id = %s", (powerbank_id,))
                connection.commit()
                flash("Powerbank deleted from inventory.", "success")
        cursor.close()
    return redirect(url_for("admin_dashboard") + "#inventory")


@app.post("/admin/rentals/<int:rental_id>/payment")
@admin_required
def record_payment(rental_id):
    with database_connection() as connection:
        cursor = connection.cursor()
        cursor.execute(
            """
            UPDATE rentals
            SET payment_status = 'paid'
            WHERE id = %s AND payment_status = 'unpaid'
              AND (status = 'returned' OR (status = 'active' AND hourly_rate IS NULL))
            """,
            (rental_id,),
        )
        connection.commit()
        flash(
            "Payment recorded."
            if cursor.rowcount
            else "Payment can be recorded after an hourly rental is returned, or for an older fixed-fee rental.",
            "success" if cursor.rowcount else "error",
        )
        cursor.close()
    return redirect(url_for("admin_dashboard") + "#rentals")


@app.post("/admin/rentals/<int:rental_id>/pickup")
@admin_required
def confirm_pickup(rental_id):
    with database_connection() as connection:
        connection.start_transaction()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT r.hourly_rate, r.picked_up_at, r.status, p.status AS powerbank_status
            FROM rentals AS r
            JOIN powerbanks AS p ON p.id = r.powerbank_id
            WHERE r.id = %s
            FOR UPDATE
            """,
            (rental_id,),
        )
        rental = cursor.fetchone()
        if not rental:
            connection.rollback()
            flash("Rental not found.", "error")
        elif rental["status"] != "active" or rental["hourly_rate"] is None:
            connection.rollback()
            flash("This rental is not awaiting hourly pickup confirmation.", "error")
        elif rental["picked_up_at"] is not None:
            connection.rollback()
            flash("Pickup has already been confirmed for this rental.", "error")
        elif rental["powerbank_status"] != "borrowed":
            connection.rollback()
            flash("The powerbank status does not match this rental. Check inventory before retrying.", "error")
        else:
            cursor.execute(
                """
                UPDATE rentals
                SET picked_up_at = CURRENT_TIMESTAMP
                WHERE id = %s AND status = 'active' AND picked_up_at IS NULL
                """,
                (rental_id,),
            )
            if cursor.rowcount != 1:
                connection.rollback()
                flash("Pickup could not be confirmed. Refresh and check the rental status.", "error")
            else:
                connection.commit()
                flash("Pickup confirmed. Hourly billing has started.", "success")
        cursor.close()
    return redirect(url_for("admin_dashboard") + "#rentals")


@app.post("/admin/rentals/<int:rental_id>/cancel")
@admin_required
def cancel_unpaid_rental(rental_id):
    with database_connection() as connection:
        connection.start_transaction()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT r.powerbank_id, r.payment_status, r.status, r.hourly_rate,
                   r.picked_up_at, p.status AS powerbank_status
            FROM rentals AS r
            JOIN powerbanks AS p ON p.id = r.powerbank_id
            WHERE r.id = %s
            FOR UPDATE
            """,
            (rental_id,),
        )
        rental = cursor.fetchone()
        if not rental:
            connection.rollback()
            flash("Rental not found.", "error")
        elif rental["hourly_rate"] is not None and rental["picked_up_at"] is not None:
            connection.rollback()
            flash("A picked-up hourly rental must be returned and billed; it cannot be cancelled.", "error")
        elif rental["status"] != "active" or rental["payment_status"] != "unpaid":
            connection.rollback()
            flash("Only active, unpaid rentals can be cancelled. Keep paid and completed rentals for the audit history.", "error")
        elif rental["powerbank_status"] != "borrowed":
            connection.rollback()
            flash("The powerbank status does not match this rental. Check inventory before retrying.", "error")
        else:
            cursor.execute(
                "UPDATE powerbanks SET status = 'available' WHERE id = %s AND status = 'borrowed'",
                (rental["powerbank_id"],),
            )
            cursor.execute(
                """
                DELETE FROM rentals
                WHERE id = %s AND status = 'active' AND payment_status = 'unpaid'
                  AND (hourly_rate IS NULL OR picked_up_at IS NULL)
                """,
                (rental_id,),
            )
            if cursor.rowcount != 1:
                connection.rollback()
                flash("The rental could not be cancelled. Refresh and check its current status.", "error")
            else:
                connection.commit()
                flash("Unpaid rental cancelled and powerbank returned to inventory.", "success")
        cursor.close()
    return redirect(url_for("admin_dashboard") + "#rentals")


@app.get("/admin/rentals/export.xlsx")
@admin_required
def export_rentals():
    with database_connection() as connection:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            f"""
            SELECT r.rental_code, r.borrower_name, r.borrower_phone,
                   r.borrower_id_number,
                   p.asset_tag, m.name AS model_name, s.name AS borrowed_at_station,
                   return_station.name AS returned_to_station,
                   r.hourly_rate, r.rental_fee, r.payment_status, r.status,
                   r.borrowed_at, r.picked_up_at,
                   {elapsed_minutes_sql()},
                   r.returned_at, a.display_name AS return_confirmed_by
            FROM rentals AS r
            JOIN powerbanks AS p ON p.id = r.powerbank_id
            JOIN powerbank_models AS m ON m.id = p.model_id
            JOIN stations AS s ON s.id = r.station_id
            LEFT JOIN stations AS return_station ON return_station.id = r.returned_to_station_id
            LEFT JOIN admins AS a ON a.id = r.return_confirmed_by
            ORDER BY r.borrowed_at DESC
            """
        )
        rentals = cursor.fetchall()
        cursor.close()

    headers = [
        "Rental code", "Borrower", "Contact number", "NVC student/staff ID",
        "Asset tag", "Powerbank model", "Borrowed from", "Returned to",
        "Hourly rate (PHP)", "Current / final charge (PHP)", "Payment status",
        "Rental status", "Requested at", "Picked up at", "Returned at", "Return confirmed by",
    ]
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Rentals"
    worksheet.append(headers)
    for cell in worksheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill(fill_type="solid", fgColor="17324D")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    worksheet.row_dimensions[1].height = 30

    for rental in rentals:
        if rental["hourly_rate"] is not None and rental["status"] == "active":
            current_fee = (
                calculate_hourly_fee(rental["hourly_rate"], rental["elapsed_minutes"])
                if rental["picked_up_at"] is not None
                else Decimal("0.00")
            )
        else:
            current_fee = rental["rental_fee"]
        if rental["hourly_rate"] is not None and rental["status"] == "active":
            payment_status = "Not due"
            rental_status = "Awaiting pickup" if rental["picked_up_at"] is None else "Active"
        else:
            payment_status = rental["payment_status"].capitalize()
            rental_status = rental["status"].capitalize()
        values = [
            rental["rental_code"], rental["borrower_name"], rental["borrower_phone"],
            rental["borrower_id_number"], rental["asset_tag"], rental["model_name"],
            rental["borrowed_at_station"], rental["returned_to_station"],
            rental["hourly_rate"], current_fee, payment_status, rental_status,
            rental["borrowed_at"], rental["picked_up_at"], rental["returned_at"],
            rental["return_confirmed_by"],
        ]
        worksheet.append([
            spreadsheet_safe(value) if isinstance(value, str) else value
            for value in values
        ])

    column_widths = [20, 28, 18, 24, 18, 24, 22, 22, 18, 26, 18, 16, 22, 22, 22, 24]
    for index, width in enumerate(column_widths, start=1):
        worksheet.column_dimensions[get_column_letter(index)].width = width
    worksheet.freeze_panes = "A2"
    worksheet.auto_filter.ref = worksheet.dimensions
    worksheet.sheet_view.showGridLines = False

    for row in worksheet.iter_rows(min_row=2):
        row[8].number_format = '"₱"#,##0.00'
        row[9].number_format = '"₱"#,##0.00'
        row[12].number_format = "yyyy-mm-dd hh:mm"
        row[13].number_format = "yyyy-mm-dd hh:mm"
        row[14].number_format = "yyyy-mm-dd hh:mm"

    output = io.BytesIO()
    workbook.save(output)
    response = Response(
        output.getvalue(),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response.headers["Content-Disposition"] = 'attachment; filename="nvc-chargehub-rentals.xlsx"'
    return response


def spreadsheet_safe(value):
    text = "" if value is None else str(value)
    if text.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


@app.post("/admin/rentals/<int:rental_id>/return")
@admin_required
def confirm_return(rental_id):
    return_station_id = valid_id(request.form.get("return_station_id"))
    if not return_station_id:
        flash("Choose the station where the powerbank was returned.", "error")
        return redirect(url_for("admin_dashboard") + "#rentals")

    with database_connection() as connection:
        connection.start_transaction()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            "SELECT id FROM stations WHERE id = %s AND is_active = 1 FOR UPDATE",
            (return_station_id,),
        )
        return_station = cursor.fetchone()
        if not return_station:
            connection.rollback()
            flash("Choose an active return station.", "error")
            cursor.close()
            return redirect(url_for("admin_dashboard") + "#rentals")
        cursor.execute(
            f"""
            SELECT r.powerbank_id, r.payment_status, r.status, r.hourly_rate,
                   r.picked_up_at, r.rental_fee,
                   {elapsed_minutes_sql()},
                   p.status AS powerbank_status
            FROM rentals AS r
            JOIN powerbanks AS p ON p.id = r.powerbank_id
            WHERE r.id = %s
            FOR UPDATE
            """,
            (rental_id,),
        )
        rental = cursor.fetchone()
        if not rental:
            connection.rollback()
            flash("Rental not found.", "error")
        elif rental["status"] != "active":
            connection.rollback()
            flash("This rental has already been returned.", "error")
        elif rental["hourly_rate"] is not None and rental["picked_up_at"] is None:
            connection.rollback()
            flash("Confirm pickup before returning this hourly rental.", "error")
        elif rental["hourly_rate"] is None and rental["payment_status"] != "paid":
            connection.rollback()
            flash("Record payment before confirming the return of this older fixed-fee rental.", "error")
        else:
            if rental["hourly_rate"] is not None:
                final_fee = calculate_hourly_fee(
                    rental["hourly_rate"], rental["elapsed_minutes"]
                )
                final_payment_status = "paid" if final_fee == 0 else "unpaid"
            else:
                final_fee = rental["rental_fee"]
                final_payment_status = "paid"
            cursor.execute(
                """
                UPDATE rentals
                SET status = 'returned', rental_fee = %s, payment_status = %s,
                    returned_at = CURRENT_TIMESTAMP,
                    returned_to_station_id = %s, return_confirmed_by = %s
                WHERE id = %s
                """,
                (
                    final_fee, final_payment_status, return_station_id,
                    session["admin_id"], rental_id,
                ),
            )
            cursor.execute(
                """
                UPDATE powerbanks SET status = 'available', station_id = %s
                WHERE id = %s AND status = 'borrowed'
                """,
                (return_station_id, rental["powerbank_id"]),
            )
            if cursor.rowcount != 1:
                connection.rollback()
                flash("The powerbank inventory status did not match this rental; check the inventory before retrying.", "error")
            else:
                connection.commit()
                if rental["hourly_rate"] is not None and final_fee > 0:
                    flash(
                        f"Return confirmed. Final charge is ₱{final_fee:,.2f}; record the payment when received.",
                        "success",
                    )
                else:
                    flash("Return confirmed and powerbank is available again.", "success")
        cursor.close()
    return redirect(url_for("admin_dashboard") + "#rentals")


if __name__ == "__main__":
    try:
        with database_connection() as connection:
            cursor = connection.cursor()
            cursor.execute("SELECT 1")
            cursor.fetchone()
            cursor.close()
    except DATABASE_ERROR_TYPES as error:
        database_name = "PostgreSQL" if using_postgres() else "XAMPP MySQL"
        raise SystemExit(
            f"Cannot connect to the {database_name} database. Check your database connection settings "
            "and run setup_database.py.\n"
            f"Database error: {error}"
        )

    app.run(
        host=os.getenv("APP_HOST", "127.0.0.1"),
        port=int(os.getenv("APP_PORT", "5000")),
        debug=False,
    )
