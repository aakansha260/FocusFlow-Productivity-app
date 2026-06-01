import calendar
import datetime
import math
import hashlib
import smtplib
import os
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage

import bcrypt
import jwt
from flask import current_app, jsonify, request
from mysql.connector import Error, IntegrityError

from database.db_connection import get_db_connection

try:
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token as google_id_token
except ImportError:
    google_requests = None
    google_id_token = None


EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
RESET_TOKEN_EXPIRY_MINUTES = 30
DEVICE_INVITE_EXPIRY_MINUTES = 60


def json_error(message, status_code):
    return jsonify({"message": message}), status_code


def normalize_email(email):
    return (email or "").strip().lower()


def normalize_name(name):
    return (name or "").strip()


def normalize_identifier(value):
    return (value or "").strip()


def normalize_domain(value):
    raw = (value or "").strip().lower()
    if not raw:
        return ""
    if "://" in raw:
        parsed = urllib.parse.urlparse(raw)
        return (parsed.hostname or "").lower()
    return raw.split("/")[0]


def is_valid_domain(domain):
    if not domain or len(domain) > 253:
        return False
    if "." not in domain:
        return False
    if domain.startswith(".") or domain.endswith("."):
        return False
    labels = domain.split(".")
    tld = labels[-1]
    if len(tld) < 2 or len(tld) > 63 or not tld.isalpha():
        return False
    label_re = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
    for label in labels:
        if not label_re.match(label):
            return False
    return True


def is_valid_email(email):
    return bool(EMAIL_REGEX.match(email))


def password_has_letters_and_numbers(password):
    return bool(re.search(r"[A-Za-z]", password)) and bool(re.search(r"\d", password))


def parse_iso_datetime(value):
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        timestamp = float(value)
        if timestamp > 1_000_000_000_000:
            timestamp /= 1000.0
        return datetime.datetime.utcfromtimestamp(timestamp)
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    try:
        parsed = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo:
        parsed = parsed.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return parsed


def coerce_duration_minutes(payload):
    if payload is None:
        return None
    for key in ("duration_minutes", "durationMinutes", "duration_min", "durationMin", "duration"):
        if key in payload and payload[key] is not None:
            return int(round(float(payload[key])))
    for key in ("duration_seconds", "durationSeconds", "duration_secs"):
        if key in payload and payload[key] is not None:
            seconds = float(payload[key])
            if seconds <= 0:
                return 0
            return max(1, int(math.ceil(seconds / 60)))
    for key in ("duration_ms", "durationMilliseconds", "duration_milliseconds"):
        if key in payload and payload[key] is not None:
            ms = float(payload[key])
            if ms <= 0:
                return 0
            return max(1, int(math.ceil(ms / 60000)))
    return None


def coerce_duration_seconds(payload):
    if payload is None:
        return None
    for key in ("duration_seconds", "durationSeconds", "duration_secs"):
        if key in payload and payload[key] is not None:
            return int(round(float(payload[key])))
    for key in ("duration_ms", "durationMilliseconds", "duration_milliseconds"):
        if key in payload and payload[key] is not None:
            ms = float(payload[key])
            if ms <= 0:
                return 0
            return int(round(ms / 1000.0))
    return None


def normalize_timezone_offset(value):
    if value is None or value == "":
        return None
    try:
        minutes = int(round(float(value)))
    except (TypeError, ValueError):
        return None
    if minutes < -720 or minutes > 840:
        return None
    return minutes


def get_device_timezone_offset(cursor, device_id):
    if not table_exists(cursor, "devices"):
        return None
    columns = get_table_columns(cursor, "devices")
    if "timezone_offset_minutes" not in columns:
        return None
    cursor.execute(
        "SELECT timezone_offset_minutes FROM devices WHERE id = %s",
        (device_id,),
    )
    row = cursor.fetchone()
    if not row:
        return None
    if isinstance(row, dict):
        value = row.get("timezone_offset_minutes")
    else:
        value = row[0]
    try:
        if value is None:
            return None
        return int(value)
    except (TypeError, ValueError):
        return None


def get_default_timezone_offset_minutes(base_utc=None):
    now_utc = base_utc or datetime.datetime.utcnow().replace(tzinfo=datetime.timezone.utc)
    try:
        local_now = now_utc.astimezone()
    except ValueError:
        local_now = datetime.datetime.now().astimezone()
    offset = local_now.utcoffset() or datetime.timedelta(0)
    return int(offset.total_seconds() // 60)


def get_local_day_bounds_utc(offset_minutes, base_utc=None):
    offset = datetime.timedelta(minutes=offset_minutes or 0)
    now_utc = base_utc or datetime.datetime.utcnow()
    local_now = now_utc + offset
    local_date = local_now.date()
    local_start = datetime.datetime.combine(local_date, datetime.time.min)
    start_utc = local_start - offset
    end_utc = start_utc + datetime.timedelta(days=1)
    return start_utc, end_utc, local_date


def generate_jwt_token(user_id):
    payload = {
        "user_id": user_id,
        "exp": datetime.datetime.utcnow() + datetime.timedelta(days=1),
    }
    return jwt.encode(
        payload,
        current_app.config["JWT_SECRET_KEY"],
        algorithm="HS256",
    )


def hash_reset_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def smtp_configured():
    return bool(
        os.environ.get("SMTP_HOST")
        and os.environ.get("SMTP_PORT")
        and os.environ.get("SMTP_USERNAME")
        and os.environ.get("SMTP_PASSWORD")
        and os.environ.get("SMTP_FROM_EMAIL")
    )


def send_password_reset_email(recipient_email, reset_link):
    message = EmailMessage()
    message["Subject"] = "Reset your FocusFlow password"
    message["From"] = os.environ.get("SMTP_FROM_EMAIL")
    message["To"] = recipient_email
    message.set_content(
        "\n".join(
            [
                "We received a request to reset your FocusFlow password.",
                "",
                "Use the link below to choose a new password:",
                reset_link,
                "",
                f"This link will expire in {RESET_TOKEN_EXPIRY_MINUTES} minutes.",
                "If you did not request this, you can ignore this email.",
            ]
        )
    )

    smtp_host = os.environ.get("SMTP_HOST")
    smtp_port = int(os.environ.get("SMTP_PORT", "587"))
    smtp_username = os.environ.get("SMTP_USERNAME", "")
    smtp_password = os.environ.get("SMTP_PASSWORD", "")
    smtp_use_tls = os.environ.get("SMTP_USE_TLS", "true").lower() == "true"

    with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as server:
        server.ehlo()
        if smtp_use_tls:
            server.starttls()
            server.ehlo()
        if smtp_username:
            server.login(smtp_username, smtp_password)
        server.send_message(message)


def send_device_invite_email(recipient_email, recipient_name, device_name, invite_link):
    greeting_name = recipient_name or "there"
    message = EmailMessage()
    message["Subject"] = f"Add {device_name} to your FocusFlow workspace"
    message["From"] = os.environ.get("SMTP_FROM_EMAIL")
    message["To"] = recipient_email
    message.set_content(
        "\n".join(
            [
                f"Hi {greeting_name},",
                "",
                f"You asked to add {device_name} to your FocusFlow workspace.",
                "Open the secure link below on the device you want to connect:",
                invite_link,
                "",
                "After opening it on that device, complete the agent installation step.",
                f"This invite expires in {DEVICE_INVITE_EXPIRY_MINUTES} minutes.",
            ]
        )
    )

    smtp_host = os.environ.get("SMTP_HOST")
    smtp_port = int(os.environ.get("SMTP_PORT", "587"))
    smtp_username = os.environ.get("SMTP_USERNAME", "")
    smtp_password = os.environ.get("SMTP_PASSWORD", "")
    smtp_use_tls = os.environ.get("SMTP_USE_TLS", "true").lower() == "true"

    with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as server:
        server.ehlo()
        if smtp_use_tls:
            server.starttls()
            server.ehlo()
        if smtp_username:
            server.login(smtp_username, smtp_password)
        server.send_message(message)


def get_user_by_email(email):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        cursor.execute("SELECT * FROM users WHERE email = %s", (email,))
        return cursor.fetchone()
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def get_user_by_id(user_id):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        cursor.execute("SELECT * FROM users WHERE id = %s", (user_id,))
        return cursor.fetchone()
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def get_active_devices_for_user(user_id):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT id, name, status, agent_detected_at, created_at
            FROM devices
            WHERE user_id = %s AND status = 'active'
            ORDER BY created_at DESC
            """,
            (user_id,),
        )
        return cursor.fetchall()
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def get_dashboard_device_id(user_id):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        if not table_exists(cursor, "devices"):
            return None
        has_app_usage = table_exists(cursor, "app_usage")
        has_site_usage = table_exists(cursor, "site_usage")

        joins = []
        max_fields = ["COALESCE(d.created_at, '1970-01-01')"]
        if has_app_usage:
            joins.append("LEFT JOIN app_usage a ON a.device_id = d.id")
            max_fields.append("COALESCE(MAX(a.start_time), '1970-01-01')")
        if has_site_usage:
            joins.append("LEFT JOIN site_usage s ON s.device_id = d.id")
            max_fields.append("COALESCE(MAX(s.start_time), '1970-01-01')")

        join_sql = "\n            ".join(joins)
        max_expr = "GREATEST(" + ", ".join(max_fields) + ")"

        cursor.execute(
            f"""
            SELECT d.id, {max_expr} AS last_activity
            FROM devices d
            {join_sql}
            WHERE d.user_id = %s AND d.status = 'active'
            GROUP BY d.id
            ORDER BY last_activity DESC, d.created_at DESC
            LIMIT 1
            """,
            (user_id,),
        )
        row = cursor.fetchone()
        return row["id"] if row else None
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def create_device_invite(user_id, device_name, raw_token, token_hash, expires_at):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor()
        cursor.execute(
            """
            INSERT INTO device_invites (user_id, device_name, token_hash, raw_token, expires_at)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (user_id, device_name, token_hash, raw_token, expires_at),
        )
        connection.commit()
        return cursor.lastrowid
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def get_valid_device_invite(token_hash):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT di.*, u.email, u.name AS user_name
            FROM device_invites di
            JOIN users u ON u.id = di.user_id
            WHERE di.token_hash = %s
            AND di.used_at IS NULL
            AND di.expires_at > UTC_TIMESTAMP()
            ORDER BY di.id DESC
            LIMIT 1
            """,
            (token_hash,),
        )
        return cursor.fetchone()
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def get_reusable_device_invite(user_id, device_name):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT di.*, u.email, u.name AS user_name
            FROM device_invites di
            JOIN users u ON u.id = di.user_id
            WHERE di.user_id = %s
            AND di.device_name = %s
            AND di.used_at IS NULL
            AND di.expires_at > UTC_TIMESTAMP()
            AND di.raw_token IS NOT NULL
            ORDER BY di.id DESC
            LIMIT 1
            """,
            (user_id, device_name),
        )
        return cursor.fetchone()
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def get_device_invite_by_token(token_hash):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT di.*, u.email, u.name AS user_name
            FROM device_invites di
            JOIN users u ON u.id = di.user_id
            WHERE di.token_hash = %s
            AND di.expires_at > UTC_TIMESTAMP()
            ORDER BY di.id DESC
            LIMIT 1
            """,
            (token_hash,),
        )
        return cursor.fetchone()
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def get_device_for_invite(invite_id):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT *
            FROM devices
            WHERE invite_id = %s
            ORDER BY id DESC
            LIMIT 1
            """,
            (invite_id,),
        )
        return cursor.fetchone()
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def mark_device_invite_opened(invite_id):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor()
        cursor.execute(
            """
            UPDATE device_invites
            SET opened_at = COALESCE(opened_at, UTC_TIMESTAMP())
            WHERE id = %s
            """,
            (invite_id,),
        )
        connection.commit()
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def register_device_agent(
    invite_id,
    user_id,
    device_name,
    hostname,
    platform_name,
    agent_version,
):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor()
        agent_key = secrets.token_urlsafe(24)
        cursor.execute(
            """
            INSERT INTO devices (
                user_id,
                name,
                status,
                invite_id,
                agent_key,
                hostname,
                platform,
                agent_version,
                agent_detected_at,
                last_seen_at
            )
            VALUES (%s, %s, 'active', %s, %s, %s, %s, %s, UTC_TIMESTAMP(), UTC_TIMESTAMP())
            """,
            (
                user_id,
                device_name,
                invite_id,
                agent_key,
                hostname or None,
                platform_name or None,
                agent_version or None,
            ),
        )
        device_id = cursor.lastrowid
        cursor.execute(
            """
            UPDATE device_invites
            SET used_at = UTC_TIMESTAMP(),
                opened_at = COALESCE(opened_at, UTC_TIMESTAMP()),
                agent_registered_at = UTC_TIMESTAMP()
            WHERE id = %s
            """,
            (invite_id,),
        )
        connection.commit()
        return {"device_id": device_id, "agent_key": agent_key}
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def update_device_heartbeat(device_id, agent_key, tz_offset_minutes=None):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        columns = get_table_columns(cursor, "devices")
        set_clauses = ["last_seen_at = UTC_TIMESTAMP()"]
        values = []
        if tz_offset_minutes is not None and "timezone_offset_minutes" in columns:
            set_clauses.append("timezone_offset_minutes = %s")
            values.append(tz_offset_minutes)
        cursor.execute(
            f"""
            UPDATE devices
            SET {", ".join(set_clauses)}
            WHERE id = %s AND agent_key = %s
            """,
            (*values, device_id, agent_key),
        )
        connection.commit()
        if cursor.rowcount == 0:
            cursor.execute(
                "SELECT id, name, status, last_seen_at, agent_key FROM devices WHERE id = %s",
                (device_id,),
            )
            existing = cursor.fetchone()
            try:
                current_app.logger.warning(
                    "heartbeat mismatch id=%s provided_key=%s db_key=%s",
                    device_id,
                    agent_key,
                    existing.get("agent_key") if existing else None,
                )
            except Exception:
                pass
            if existing and existing.get("agent_key") == agent_key:
                cursor.execute(
                    """
                    UPDATE devices
                    SET last_seen_at = UTC_TIMESTAMP()
                    WHERE id = %s
                    """,
                    (device_id,),
                )
                connection.commit()
                return {
                    "id": existing["id"],
                    "name": existing["name"],
                    "status": existing["status"],
                    "last_seen_at": existing.get("last_seen_at"),
                }
            if existing and not existing.get("agent_key"):
                cursor.execute(
                    """
                    UPDATE devices
                    SET agent_key = %s, last_seen_at = UTC_TIMESTAMP()
                    WHERE id = %s
                    """,
                    (agent_key, device_id),
                )
                if tz_offset_minutes is not None and "timezone_offset_minutes" in columns:
                    cursor.execute(
                        """
                        UPDATE devices
                        SET timezone_offset_minutes = %s
                        WHERE id = %s
                        """,
                        (tz_offset_minutes, device_id),
                    )
                connection.commit()
                return {
                    "id": existing["id"],
                    "name": existing["name"],
                    "status": existing["status"],
                    "last_seen_at": existing.get("last_seen_at"),
                }
            return None
        cursor.execute(
            "SELECT id, name, status, last_seen_at FROM devices WHERE id = %s",
            (device_id,),
        )
        return cursor.fetchone()
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def bind_agent_key(device_id, agent_key, tz_offset_minutes=None):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        columns = get_table_columns(cursor, "devices")
        set_clauses = ["agent_key = %s", "last_seen_at = UTC_TIMESTAMP()"]
        values = [agent_key]
        if tz_offset_minutes is not None and "timezone_offset_minutes" in columns:
            set_clauses.append("timezone_offset_minutes = %s")
            values.append(tz_offset_minutes)
        cursor.execute(
            """
            UPDATE devices
            SET {set_clause}
            WHERE id = %s
            """.format(set_clause=", ".join(set_clauses)),
            (*values, device_id),
        )
        connection.commit()
        if cursor.rowcount == 0:
            return None
        cursor.execute(
            "SELECT id, name, status, last_seen_at FROM devices WHERE id = %s",
            (device_id,),
        )
        return cursor.fetchone()
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def insert_email_user(name, email, password_hash):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor()
        cursor.execute(
            """
            INSERT INTO users (name, email, password_hash, created_at)
            VALUES (%s, %s, %s, NOW())
            """,
            (name or None, email, password_hash),
        )
        connection.commit()
        return cursor.lastrowid
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def insert_google_user(name, email, google_id):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor()
        cursor.execute(
            """
            INSERT INTO users (name, email, google_id, created_at)
            VALUES (%s, %s, %s, NOW())
            """,
            (name or None, email, google_id),
        )
        connection.commit()
        return cursor.lastrowid
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def update_google_profile(user_id, google_id, name):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor()
        cursor.execute(
            """
            UPDATE users
            SET google_id = %s,
                name = COALESCE(NULLIF(name, ''), %s)
            WHERE id = %s
            """,
            (google_id, name or None, user_id),
        )
        connection.commit()
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def store_reset_token(user_id, token_hash, expires_at):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor()
        cursor.execute(
            "UPDATE password_reset_tokens SET used_at = UTC_TIMESTAMP() WHERE user_id = %s AND used_at IS NULL",
            (user_id,),
        )
        cursor.execute(
            """
            INSERT INTO password_reset_tokens (user_id, token_hash, expires_at)
            VALUES (%s, %s, %s)
            """,
            (user_id, token_hash, expires_at),
        )
        connection.commit()
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def get_valid_reset_token(token_hash):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT * FROM password_reset_tokens
            WHERE token_hash = %s
            AND used_at IS NULL
            AND expires_at > UTC_TIMESTAMP()
            ORDER BY id DESC
            LIMIT 1
            """,
            (token_hash,),
        )
        return cursor.fetchone()
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def update_password(user_id, password_hash):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor()
        cursor.execute(
            "UPDATE users SET password_hash = %s WHERE id = %s",
            (password_hash, user_id),
        )
        cursor.execute(
            "UPDATE password_reset_tokens SET used_at = UTC_TIMESTAMP() WHERE user_id = %s AND used_at IS NULL",
            (user_id,),
        )
        connection.commit()
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def verify_google_token(token):
    client_id = current_app.config.get("GOOGLE_CLIENT_ID", "")
    if not client_id:
        return None, "Google sign-in is not configured on the server."

    if google_id_token and google_requests:
        try:
            id_info = google_id_token.verify_oauth2_token(
                token,
                google_requests.Request(),
                client_id,
            )
        except ValueError:
            return None, "Invalid Google token"
    else:
        encoded_token = urllib.parse.quote(token, safe="")
        url = f"https://oauth2.googleapis.com/tokeninfo?id_token={encoded_token}"
        try:
            with urllib.request.urlopen(url, timeout=10) as response:
                import json

                id_info = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError:
            return None, "Invalid Google token"
        except urllib.error.URLError:
            return None, "Google sign-in is unavailable right now"

        if id_info.get("aud") != client_id:
            return None, "Invalid Google token"

    if not id_info.get("email") or str(id_info.get("email_verified")).lower() != "true":
        return None, "Invalid Google token"

    return {
        "name": normalize_name(id_info.get("name")),
        "email": normalize_email(id_info.get("email")),
        "google_id": id_info.get("sub"),
    }, None


def signup():
    data = request.get_json(silent=True) or {}

    name = normalize_name(data.get("name"))
    email = normalize_email(data.get("email"))
    password = data.get("password") or ""
    confirm_password = data.get("confirmPassword") or ""

    if not name or not email or not password or not confirm_password:
        return json_error("All fields are required", 400)

    if not is_valid_email(email):
        return json_error("Enter a valid email address", 400)

    if len(password) < 8:
        return json_error("Password must be at least 8 characters", 400)

    if not password_has_letters_and_numbers(password):
        return json_error("Password must contain letters and numbers", 400)

    if password != confirm_password:
        return json_error("Passwords do not match", 400)

    if get_user_by_email(email):
        return json_error("Email already registered. Please login.", 409)

    hashed_password = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()

    try:
        insert_email_user(name, email, hashed_password)
    except IntegrityError:
        return json_error("Email already registered. Please login.", 409)
    except Error:
        return json_error("Unable to create account right now", 500)

    return jsonify({"message": "Account created successfully"}), 201


def login():
    data = request.get_json(silent=True) or {}

    email = normalize_email(data.get("email"))
    password = data.get("password") or ""

    if not email:
        return json_error("Email is required", 400)

    if not password:
        return json_error("Password is required", 400)

    user = get_user_by_email(email)
    if not user:
        return json_error("Invalid email or password", 401)

    if user["password_hash"] is None:
        return json_error(
            "This account was created using Google. Please sign in with Google.",
            400,
        )

    if not bcrypt.checkpw(password.encode(), user["password_hash"].encode()):
        return json_error("Invalid email or password", 401)

    token = generate_jwt_token(user["id"])
    return jsonify({"message": "Login successful", "token": token})


def google_auth():
    data = request.get_json(silent=True) or {}
    token = data.get("token") or data.get("credential") or ""

    if not token:
        return json_error("Google token is required", 400)

    google_user, error_message = verify_google_token(token)
    if error_message:
        return json_error(error_message, 401)

    user = get_user_by_email(google_user["email"])

    try:
        if user:
            if not user.get("google_id") or not user.get("name"):
                update_google_profile(
                    user["id"],
                    google_user["google_id"],
                    google_user.get("name"),
                )
            user_id = user["id"]
        else:
            user_id = insert_google_user(
                google_user.get("name"),
                google_user["email"],
                google_user["google_id"],
            )
    except IntegrityError:
        existing_user = get_user_by_email(google_user["email"])
        user_id = existing_user["id"]
    except Error:
        return json_error("Unable to process Google login right now", 500)

    jwt_token = generate_jwt_token(user_id)
    return jsonify({"message": "Login successful", "token": jwt_token})


def get_google_config():
    return jsonify(
        {
            "googleClientId": current_app.config.get("GOOGLE_CLIENT_ID", ""),
            "googleEnabled": bool(current_app.config.get("GOOGLE_CLIENT_ID", "")),
        }
    )


def send_device_invite(current_user):
    data = request.get_json(silent=True) or {}
    device_name = normalize_name(data.get("deviceName"))

    if not device_name:
        return json_error("Device name is required", 400)

    reusable_invite = get_reusable_device_invite(current_user["id"], device_name)
    if reusable_invite:
        raw_token = reusable_invite["raw_token"]
    else:
        raw_token = secrets.token_urlsafe(32)
        token_hash = hash_reset_token(raw_token)
        expires_at = datetime.datetime.utcnow() + datetime.timedelta(
            minutes=DEVICE_INVITE_EXPIRY_MINUTES
        )
        create_device_invite(
            current_user["id"],
            device_name,
            raw_token,
            token_hash,
            expires_at,
        )

    invite_link = (
        f"{request.url_root.rstrip('/')}/device-invite?token={urllib.parse.quote(raw_token)}"
    )
    response = {
        "message": f"Invite link sent to {current_user['email']}.",
        "inviteSentTo": current_user["email"],
        "deviceName": device_name,
        "expiresInSeconds": DEVICE_INVITE_EXPIRY_MINUTES * 60,
    }
    email_sent = False

    if smtp_configured():
        try:
            send_device_invite_email(
                current_user["email"],
                current_user.get("name"),
                device_name,
                invite_link,
            )
            email_sent = True
        except smtplib.SMTPAuthenticationError as exc:
            current_app.logger.exception("SMTP authentication failed: %s", exc)
            response["debugMessage"] = (
                "Invite email delivery failed. Check your SMTP credentials. "
                "Use the local invite link below while developing."
            )
        except Exception as exc:
            current_app.logger.exception("Failed to send device invite email: %s", exc)
            response["debugMessage"] = (
                "Invite email delivery failed while contacting the SMTP server. "
                "Use the local invite link below while developing."
            )

    if not email_sent and current_app.debug:
        response["inviteLink"] = invite_link
        response["debugMessage"] = response.get(
            "debugMessage",
            "Email delivery is not configured. Use the local invite link below.",
        )

    return jsonify(response)


def get_device_invite_details():
    raw_token = request.args.get("token") or ""
    if not raw_token:
        return json_error("Invite token is required", 400)

    invite = get_device_invite_by_token(hash_reset_token(raw_token))
    if not invite:
        return json_error("This invite link is invalid or has expired", 400)

    mark_device_invite_opened(invite["id"])

    return jsonify(
        {
            "deviceName": invite["device_name"],
            "email": invite["email"],
            "userName": invite.get("user_name"),
            "expiresAt": invite["expires_at"].isoformat()
            if hasattr(invite["expires_at"], "isoformat")
            else str(invite["expires_at"]),
        }
    )


def get_device_invite_status():
    raw_token = request.args.get("token") or ""
    if not raw_token:
        return json_error("Invite token is required", 400)

    invite = get_device_invite_by_token(hash_reset_token(raw_token))
    if not invite:
        return json_error("This invite link is invalid or has expired", 400)

    device = get_device_for_invite(invite["id"])

    return jsonify(
        {
            "connected": bool(device),
            "device": {
                "id": device["id"],
                "name": device["name"],
                "hostname": device.get("hostname"),
                "platform": device.get("platform"),
                "lastSeenAt": device["last_seen_at"].isoformat()
                if device.get("last_seen_at")
                and hasattr(device["last_seen_at"], "isoformat")
                else (
                    str(device["last_seen_at"]) if device.get("last_seen_at") else None
                ),
            }
            if device
            else None,
        }
    )


def register_agent():
    data = request.get_json(silent=True) or {}
    raw_token = data.get("token") or ""
    hostname = normalize_name(data.get("hostname"))
    platform_name = normalize_name(data.get("platform"))
    agent_version = normalize_name(data.get("agentVersion"))

    if not raw_token:
        return json_error("Invite token is required", 400)

    invite = get_valid_device_invite(hash_reset_token(raw_token))
    if not invite:
        return json_error("This invite link is invalid or has expired", 400)

    existing_device = get_device_for_invite(invite["id"])
    if existing_device:
        return jsonify(
            {
                "message": f"{invite['device_name']} is already connected.",
                "device": {
                    "id": existing_device["id"],
                    "name": existing_device["name"],
                },
                "agentKey": existing_device.get("agent_key"),
            }
        )

    registration = register_device_agent(
        invite["id"],
        invite["user_id"],
        invite["device_name"],
        hostname,
        platform_name,
        agent_version,
    )

    try:
        seed_default_website_rules(registration["device_id"])
    except Error:
        pass

    return jsonify(
        {
            "message": f"{invite['device_name']} is now connected.",
            "device": {
                "id": registration["device_id"],
                "name": invite["device_name"],
                "agentDetected": True,
            },
            "agentKey": registration["agent_key"],
        }
    )


def agent_heartbeat():
    data = request.get_json(silent=True) or {}
    device_id = data.get("deviceId")
    agent_key = data.get("agentKey") or ""
    tz_offset = normalize_timezone_offset(
        data.get("timezoneOffsetMinutes")
        or data.get("timezone_offset_minutes")
        or data.get("tzOffsetMinutes")
    )
    try:
        current_app.logger.info(
            "agent_heartbeat device_id=%s agent_key=%s tz_offset=%s",
            device_id,
            agent_key,
            tz_offset,
        )
    except Exception:
        pass

    if not device_id or not agent_key:
        return json_error("deviceId and agentKey are required", 400)

    device = update_device_heartbeat(device_id, agent_key, tz_offset)
    if not device and (request.remote_addr or "") in {"127.0.0.1", "::1"}:
        device = bind_agent_key(device_id, agent_key, tz_offset)
    if not device:
        return json_error("Invalid device heartbeat", 401)

    return jsonify(
        {
            "message": "Heartbeat received",
            "device": {
                "id": device["id"],
                "name": device["name"],
                "status": device["status"],
            },
        }
    )


def log_usage():
    data = request.get_json(silent=True) or {}
    device_id = data.get("deviceId")
    agent_key = data.get("agentKey") or ""
    tz_offset = normalize_timezone_offset(
        data.get("timezoneOffsetMinutes")
        or data.get("timezone_offset_minutes")
        or data.get("tzOffsetMinutes")
    )
    try:
        current_app.logger.info(
            "log_usage device_id=%s agent_key=%s tz_offset=%s",
            device_id,
            agent_key,
            tz_offset,
        )
    except Exception:
        pass

    if not device_id or not agent_key:
        return json_error("deviceId and agentKey are required", 400)

    device = update_device_heartbeat(device_id, agent_key, tz_offset)
    if not device and (request.remote_addr or "") in {"127.0.0.1", "::1"}:
        device = bind_agent_key(device_id, agent_key, tz_offset)
    if not device:
        return json_error("Invalid device heartbeat", 401)

    app_usage = data.get("appUsage") or data.get("app_usage") or []
    site_usage = data.get("siteUsage") or data.get("site_usage") or []

    if not isinstance(app_usage, list) or not isinstance(site_usage, list):
        return json_error("appUsage and siteUsage must be lists", 400)

    connection = None
    cursor = None
    inserted_apps = 0
    inserted_sites = 0
    skipped_apps_not_in_catalog = 0
    skipped_sites_not_in_catalog = 0
    try:
        connection = get_db_connection()
        cursor = connection.cursor()
        if not table_exists(cursor, "app_usage") or not table_exists(cursor, "site_usage"):
            return json_error("Usage tables are not initialized", 500)
        allowed_app_identifiers = set()
        allowed_site_domains = set()

        if table_exists(cursor, "app_catalog"):
            app_catalog_columns = get_table_columns(cursor, "app_catalog")
            app_identifier_column = pick_column(app_catalog_columns, ["app_identifier"])
            if app_identifier_column:
                cursor.execute(f"SELECT {app_identifier_column} FROM app_catalog")
                for (value,) in cursor.fetchall() or []:
                    normalized_value = normalize_identifier(value).lower()
                    if normalized_value:
                        allowed_app_identifiers.add(normalized_value)
            if "classification" in app_catalog_columns and "is_productive" in app_catalog_columns:
                cursor.execute(
                    """
                    UPDATE app_catalog
                    SET is_productive = CASE
                        WHEN LOWER(TRIM(classification)) = 'productive' THEN 1
                        WHEN LOWER(TRIM(classification)) = 'unproductive' THEN 0
                        ELSE NULL
                    END
                    WHERE classification IS NOT NULL
                    """
                )
        if table_exists(cursor, "site_catalog"):
            site_catalog_columns = get_table_columns(cursor, "site_catalog")
            site_domain_column = pick_column(site_catalog_columns, ["domain", "host", "url"])
            if site_domain_column:
                cursor.execute(f"SELECT {site_domain_column} FROM site_catalog")
                for (value,) in cursor.fetchall() or []:
                    normalized_value = normalize_domain(value)
                    if normalized_value:
                        allowed_site_domains.add(normalized_value)
        blocked_domains = collect_blocked_domains(cursor, device_id)

        for entry in app_usage:
            if not isinstance(entry, dict):
                continue
            identifier = normalize_identifier(
                entry.get("app_identifier")
                or entry.get("appIdentifier")
                or entry.get("identifier")
                or entry.get("appName")
                or entry.get("name")
            )
            print("Incoming app:", identifier) 
            if not identifier or identifier.lower() not in allowed_app_identifiers:
                skipped_apps_not_in_catalog += 1
                continue
            start_time = parse_iso_datetime(
                entry.get("start_time") or entry.get("startTime") or entry.get("start")
            )
            end_time = parse_iso_datetime(
                entry.get("end_time") or entry.get("endTime") or entry.get("end")
            )
            duration_seconds = coerce_duration_seconds(entry)
            duration_minutes = None if duration_seconds is not None else coerce_duration_minutes(entry)
            if duration_minutes is None and start_time and end_time:
                duration_minutes = int(
                    round((end_time - start_time).total_seconds() / 60)
                )
            if duration_seconds is None and start_time and end_time:
                duration_seconds = int(round((end_time - start_time).total_seconds()))
            if start_time is None:
                if duration_minutes is not None:
                    start_time = datetime.datetime.utcnow() - datetime.timedelta(
                        minutes=duration_minutes
                    )
                elif duration_seconds is not None:
                    start_time = datetime.datetime.utcnow() - datetime.timedelta(
                        seconds=duration_seconds
                    )
                else:
                    start_time = datetime.datetime.utcnow()
            if end_time is None:
                if duration_minutes is not None:
                    end_time = start_time + datetime.timedelta(minutes=duration_minutes)
                elif duration_seconds is not None:
                    end_time = start_time + datetime.timedelta(seconds=duration_seconds)

            app_payload = {
                "device_id": device_id,
                "app_identifier": identifier or None,
                "start_time": start_time,
                "end_time": end_time,
                "duration_seconds": duration_seconds,
                "duration_minutes": duration_minutes,
                "duration": duration_minutes,
            }
            query, values = build_insert(cursor, "app_usage", app_payload)
            if query:
                cursor.execute(query, values)
                inserted_apps += 1

        for entry in site_usage:
            if not isinstance(entry, dict):
                continue
            domain = normalize_domain(
                entry.get("domain") or entry.get("host") or entry.get("url")
            )
            if not domain:
                domain = normalize_domain(entry.get("site") or entry.get("name"))
            if not domain or domain not in allowed_site_domains:
                skipped_sites_not_in_catalog += 1
                continue
            if domain and domain in blocked_domains:
                continue
            start_time = parse_iso_datetime(
                entry.get("start_time") or entry.get("startTime") or entry.get("start")
            )
            end_time = parse_iso_datetime(
                entry.get("end_time") or entry.get("endTime") or entry.get("end")
            )
            duration_seconds = coerce_duration_seconds(entry)
            duration_minutes = None if duration_seconds is not None else coerce_duration_minutes(entry)
            if duration_minutes is None and start_time and end_time:
                duration_minutes = int(
                    round((end_time - start_time).total_seconds() / 60)
                )
            if duration_seconds is None and start_time and end_time:
                duration_seconds = int(round((end_time - start_time).total_seconds()))
            if start_time is None:
                if duration_minutes is not None:
                    start_time = datetime.datetime.utcnow() - datetime.timedelta(
                        minutes=duration_minutes
                    )
                elif duration_seconds is not None:
                    start_time = datetime.datetime.utcnow() - datetime.timedelta(
                        seconds=duration_seconds
                    )
                else:
                    start_time = datetime.datetime.utcnow()
            if end_time is None:
                if duration_minutes is not None:
                    end_time = start_time + datetime.timedelta(minutes=duration_minutes)
                elif duration_seconds is not None:
                    end_time = start_time + datetime.timedelta(seconds=duration_seconds)

            site_payload = {
                "device_id": device_id,
                "domain": domain or None,
                "start_time": start_time,
                "end_time": end_time,
                "duration_seconds": duration_seconds,
                "duration_minutes": duration_minutes,
                "duration": duration_minutes,
            }
            query, values = build_insert(cursor, "site_usage", site_payload)
            if query:
                cursor.execute(query, values)
                inserted_sites += 1

        connection.commit()
        return jsonify(
            {
                "message": "Usage logged",
                "appInserted": inserted_apps,
                "siteInserted": inserted_sites,
                "appSkippedNotInCatalog": skipped_apps_not_in_catalog,
                "siteSkippedNotInCatalog": skipped_sites_not_in_catalog,
            }
        )
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def collect_blocked_domains(cursor, device_id):
    blocked_domains = set()

    def add_domain(value):
        domain = normalize_domain(value)
        if not domain:
            return
        blocked_domains.add(domain)
        if domain.startswith("www."):
            blocked_domains.add(domain[4:])
        else:
            blocked_domains.add(f"www.{domain}")

    if device_id is not None and table_exists(cursor, "website_rules"):
        cursor.execute(
            """
            SELECT domain
            FROM website_rules
            WHERE device_id = %s
            AND LOWER(rule_type) = 'block'
            AND domain IS NOT NULL
            """,
            (device_id,),
        )
        for row in cursor.fetchall() or []:
            if row and row[0]:
                add_domain(row[0])

    if table_exists(cursor, "site_rules") and table_exists(cursor, "site_catalog"):
        cursor.execute(
            """
            SELECT sc.domain
            FROM site_catalog sc
            JOIN site_rules sr ON sc.id = sr.site_id
            WHERE LOWER(sr.rule) = 'block'
            AND sc.domain IS NOT NULL
            """
        )
        for row in cursor.fetchall() or []:
            if row and row[0]:
                add_domain(row[0])

    if (
        device_id is not None
        and table_exists(cursor, "website_category_rules")
        and table_exists(cursor, "site_catalog")
    ):
        cursor.execute(
            """
            SELECT sc.domain
            FROM site_catalog sc
            JOIN website_category_rules wcr
              ON sc.category = wcr.category
            WHERE wcr.device_id = %s
            AND LOWER(wcr.rule_type) = 'block'
            AND sc.domain IS NOT NULL
            """,
            (device_id,),
        )
        for row in cursor.fetchall() or []:
            if row and row[0]:
                add_domain(row[0])

    return blocked_domains


def dashboard(current_user):
    period = request.args.get("period", "today")
    requested_device_id = request.args.get("deviceId") or request.args.get("device_id")
    devices = get_active_devices_for_user(current_user["id"])
    dashboard_device_id = get_dashboard_device_id(current_user["id"])
    selected_device_id = None

    if requested_device_id:
        try:
            requested_device_id = int(requested_device_id)
        except (TypeError, ValueError):
            requested_device_id = None

    if requested_device_id:
        for device in devices:
            if device["id"] == requested_device_id:
                selected_device_id = requested_device_id
                break

    if selected_device_id:
        dashboard_device_id = selected_device_id
    active_device = None
    if dashboard_device_id and devices:
        for device in devices:
            if device["id"] == dashboard_device_id:
                active_device = device
                break
    debug_requested = (request.args.get("debug") or "").strip() in {"1", "true", "yes"}
    analytics = build_dashboard_analytics(
        dashboard_device_id or (devices[0]["id"] if devices else None),
        period=period,
        debug=debug_requested,
    )
    return jsonify(
        {
            "message": "Welcome to your dashboard",
            "requiresDeviceSetup": len(devices) == 0,
            "selectedDeviceId": dashboard_device_id,
            "user": {
                "id": current_user["id"],
                "name": current_user.get("name"),
                "email": current_user["email"],
                "google_id": current_user.get("google_id"),
                "created_at": current_user["created_at"].isoformat()
                if hasattr(current_user["created_at"], "isoformat")
                else str(current_user["created_at"]),
            },
            "devices": [
                {
                    "id": device["id"],
                    "name": device["name"],
                    "status": device["status"],
                    "agentDetectedAt": device["agent_detected_at"].isoformat()
                    if device.get("agent_detected_at")
                    and hasattr(device["agent_detected_at"], "isoformat")
                    else (
                        str(device["agent_detected_at"])
                        if device.get("agent_detected_at")
                        else None
                    ),
                }
                for device in devices
            ],
            "activeDevice": {
                "id": active_device["id"],
                "name": active_device["name"],
            }
            if active_device
            else None,
            **analytics,
        }
    )


def get_primary_device_id(current_user):
    dashboard_device_id = get_dashboard_device_id(current_user["id"])
    if dashboard_device_id:
        return dashboard_device_id
    devices = get_active_devices_for_user(current_user["id"])
    return devices[0]["id"] if devices else None


def get_primary_device_credentials(current_user):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT id, name, agent_key
            FROM devices
            WHERE user_id = %s AND status = 'active'
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (current_user["id"],),
        )
        device = cursor.fetchone()
        if not device:
            return json_error("No active device available", 400)
        return jsonify(
            {
                "device": {
                    "id": device["id"],
                    "name": device["name"],
                    "agentKey": device.get("agent_key"),
                }
            }
        )
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def get_extension_bootstrap():
    remote_addr = request.remote_addr or ""
    if remote_addr not in {"127.0.0.1", "::1"} and not remote_addr.startswith("127."):
        return json_error("Extension bootstrap is only available on localhost", 403)

    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT id, name, agent_key
            FROM devices
            WHERE status = 'active'
            ORDER BY last_seen_at DESC, created_at DESC
            LIMIT 1
            """
        )
        device = cursor.fetchone()
        if not device:
            return json_error("No active device available", 400)
        return jsonify(
            {
                "device": {
                    "id": device["id"],
                    "name": device["name"],
                    "agentKey": device.get("agent_key"),
                }
            }
        )
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def get_websites(current_user):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        if table_exists(cursor, "website_rules"):
            device_id = get_primary_device_id(current_user)
            if device_id is None:
                return jsonify([])

            if table_exists(cursor, "site_catalog"):
                cursor.execute(
                    """
                    SELECT wr.rule_id AS id,
                           sc.domain AS name,
                           sc.category,
                           sc.classification,
                           wr.rule_type AS rule
                    FROM website_rules wr
                    LEFT JOIN site_catalog sc ON sc.domain = wr.domain
                    WHERE wr.device_id = %s
                    ORDER BY sc.domain
                    """,
                    (device_id,),
                )
            else:
                cursor.execute(
                    """
                    SELECT wr.rule_id AS id,
                           wr.domain AS name,
                           NULL AS category,
                           NULL AS classification,
                           wr.rule_type AS rule
                    FROM website_rules wr
                    WHERE wr.device_id = %s
                    ORDER BY wr.domain
                    """,
                    (device_id,),
                )
            return jsonify(cursor.fetchall() or [])

        cursor.execute(
            """
            SELECT sc.id,
                   sc.domain AS name,
                   sc.category,
                   sc.classification,
                   sr.rule
            FROM site_catalog sc
            LEFT JOIN site_rules sr ON sc.id = sr.site_id
            ORDER BY sc.domain
            """
        )
        return jsonify(cursor.fetchall() or [])
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def add_website(current_user):
    data = request.get_json(silent=True) or {}
    site_id = data.get("id") or data.get("site_id")
    name = normalize_domain(data.get("name") or data.get("domain"))
    if not name:
        return json_error("Website name is required", 400)
    if not is_valid_domain(name):
        return json_error("Please enter a valid domain (e.g., example.com)", 400)

    category = normalize_name(data.get("category"))
    category = category if category else None
    classification = normalize_identifier(data.get("classification"))
    classification = classification.lower() if classification else None
    rule = normalize_identifier(data.get("rule")).lower()

    if rule and rule not in {"allow", "block"}:
        return json_error("Rule must be allow or block", 400)

    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        site_catalog_exists = table_exists(cursor, "site_catalog")
        site_catalog_has_is_productive = False
        if site_catalog_exists:
            site_catalog_has_is_productive = (
                "is_productive" in get_table_columns(cursor, "site_catalog")
            )

        def classification_to_is_productive(value):
            normalized = normalize_identifier(value)
            normalized = normalized.lower() if normalized else None
            if normalized == "productive":
                return 1
            if normalized == "unproductive":
                return 0
            return None

        def update_site_catalog_metadata(site_catalog_id, next_category, next_classification):
            if site_catalog_has_is_productive:
                cursor.execute(
                    """
                    UPDATE site_catalog
                    SET category = %s, classification = %s, is_productive = %s
                    WHERE id = %s
                    """,
                    (
                        next_category,
                        next_classification,
                        classification_to_is_productive(next_classification),
                        site_catalog_id,
                    ),
                )
            else:
                cursor.execute(
                    "UPDATE site_catalog SET category = %s, classification = %s WHERE id = %s",
                    (next_category, next_classification, site_catalog_id),
                )

        def insert_site_catalog_entry(domain_value, category_value, classification_value):
            if site_catalog_has_is_productive:
                cursor.execute(
                    """
                    INSERT INTO site_catalog (domain, category, classification, is_productive)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (
                        domain_value,
                        category_value,
                        classification_value,
                        classification_to_is_productive(classification_value),
                    ),
                )
            else:
                cursor.execute(
                    "INSERT INTO site_catalog (domain, category, classification) VALUES (%s, %s, %s)",
                    (domain_value, category_value, classification_value),
                )

        if table_exists(cursor, "website_rules"):
            device_id = get_primary_device_id(current_user)
            if device_id is None:
                return json_error("No active device available", 400)

            if site_catalog_exists:
                cursor.execute(
                    "SELECT id, domain, category, classification FROM site_catalog WHERE domain = %s",
                    (name,),
                )
                existing_catalog = cursor.fetchone()
            else:
                existing_catalog = None

            if existing_catalog and rule:
                cursor.execute(
                    "UPDATE website_rules SET rule_type = %s WHERE domain = %s AND device_id = %s",
                    (rule, name, device_id),
                )
                if category is not None or classification is not None:
                    update_site_catalog_metadata(
                        existing_catalog["id"],
                        category if category is not None else existing_catalog.get("category"),
                        classification
                        if classification is not None
                        else existing_catalog.get("classification"),
                    )
                if cursor.rowcount:
                    connection.commit()
                    return jsonify({"message": "Website updated", "id": existing_catalog["id"]})

            if site_id:
                cursor.execute(
                    "SELECT rule_id, domain FROM website_rules WHERE rule_id = %s AND device_id = %s",
                    (site_id, device_id),
                )
                existing_rule = cursor.fetchone()
                if not existing_rule:
                    return json_error("Website rule not found", 404)
                cursor.execute(
                    "SELECT rule_id FROM website_rules WHERE domain = %s AND device_id = %s",
                    (name, device_id),
                )
                duplicate_rule = cursor.fetchone()
                if duplicate_rule and duplicate_rule.get("rule_id") != site_id:
                    return json_error("Website already exists", 409)

                cursor.execute(
                    "UPDATE website_rules SET domain = %s, rule_type = %s WHERE rule_id = %s AND device_id = %s",
                    (name, rule, site_id, device_id),
                )

                if site_catalog_exists:
                    if existing_catalog:
                        update_site_catalog_metadata(
                            existing_catalog["id"],
                            category if category is not None else existing_catalog.get("category"),
                            classification
                            if classification is not None
                            else existing_catalog.get("classification"),
                        )
                    else:
                        insert_site_catalog_entry(name, category, classification)

                connection.commit()
                return jsonify({"message": "Website updated", "id": site_id})

            if existing_catalog:
                cursor.execute(
                    "SELECT rule_id FROM website_rules WHERE domain = %s AND device_id = %s",
                    (name, device_id),
                )
                existing_rule = cursor.fetchone()
                if existing_rule:
                    if rule:
                        cursor.execute(
                            "UPDATE website_rules SET rule_type = %s WHERE rule_id = %s AND device_id = %s",
                            (rule, existing_rule["rule_id"], device_id),
                        )
                    if category is not None or classification is not None:
                        update_site_catalog_metadata(
                            existing_catalog["id"],
                            category if category is not None else existing_catalog.get("category"),
                            classification
                            if classification is not None
                            else existing_catalog.get("classification"),
                        )
                    connection.commit()
                    return jsonify({"message": "Website updated", "id": existing_rule["rule_id"]})
                return json_error("Website already exists", 409)

            if site_catalog_exists:
                insert_site_catalog_entry(name, category, classification)

            cursor.execute(
                "SELECT rule_id FROM website_rules WHERE domain = %s AND device_id = %s",
                (name, device_id),
            )
            row = cursor.fetchone()
            if row:
                return json_error("Website already exists", 409)
            cursor.execute(
                "INSERT INTO website_rules (device_id, domain, rule_type) VALUES (%s, %s, %s)",
                (device_id, name, rule),
            )
            site_id = cursor.lastrowid

            connection.commit()
            return jsonify({"message": "Website saved", "id": site_id})

        cursor.execute(
            "SELECT id, domain, category, classification FROM site_catalog WHERE domain = %s",
            (name,),
        )
        existing_site = cursor.fetchone()

        if site_id:
            cursor.execute(
                "SELECT id, domain, category, classification FROM site_catalog WHERE id = %s",
                (site_id,),
            )
            current_site = cursor.fetchone()
            if not current_site:
                return json_error("Website not found", 404)
            if existing_site and existing_site.get("id") != site_id:
                return json_error("Website already exists", 409)
            if site_catalog_has_is_productive:
                next_category = category if category is not None else current_site.get("category")
                next_classification = (
                    classification
                    if classification is not None
                    else current_site.get("classification")
                )
                cursor.execute(
                    """
                    UPDATE site_catalog
                    SET domain = %s, category = %s, classification = %s, is_productive = %s
                    WHERE id = %s
                    """,
                    (
                        name,
                        next_category,
                        next_classification,
                        classification_to_is_productive(next_classification),
                        site_id,
                    ),
                )
            else:
                cursor.execute(
                    "UPDATE site_catalog SET domain = %s, category = %s, classification = %s WHERE id = %s",
                    (
                        name,
                        category if category is not None else current_site.get("category"),
                        classification if classification is not None else current_site.get("classification"),
                        site_id,
                    ),
                )
            if rule:
                cursor.execute("SELECT id FROM site_rules WHERE site_id = %s", (site_id,))
                if cursor.fetchone():
                    cursor.execute("UPDATE site_rules SET rule = %s WHERE site_id = %s", (rule, site_id))
                else:
                    cursor.execute(
                        "INSERT INTO site_rules (site_id, rule) VALUES (%s, %s)",
                        (site_id, rule),
                    )
            connection.commit()
            return jsonify({"message": "Website updated", "id": site_id})

        if existing_site:
            if rule:
                cursor.execute("SELECT id FROM site_rules WHERE site_id = %s", (existing_site["id"],))
                if cursor.fetchone():
                    cursor.execute(
                        "UPDATE site_rules SET rule = %s WHERE site_id = %s",
                        (rule, existing_site["id"]),
                    )
                else:
                    cursor.execute(
                        "INSERT INTO site_rules (site_id, rule) VALUES (%s, %s)",
                        (existing_site["id"], rule),
                    )
                if category is not None or classification is not None:
                    update_site_catalog_metadata(
                        existing_site["id"],
                        category if category is not None else existing_site.get("category"),
                        classification
                        if classification is not None
                        else existing_site.get("classification"),
                    )
                connection.commit()
                return jsonify({"message": "Website updated", "id": existing_site["id"]})
            return json_error("Website already exists", 409)
        insert_site_catalog_entry(name, category, classification)
        site_id = cursor.lastrowid

        if rule:
            cursor.execute("SELECT id FROM site_rules WHERE site_id = %s", (site_id,))
            if cursor.fetchone():
                return json_error("Website already exists", 409)
            cursor.execute(
                "INSERT INTO site_rules (site_id, rule) VALUES (%s, %s)",
                (site_id, rule),
            )

        connection.commit()
        return jsonify({"message": "Website saved", "id": site_id})
    except Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        return json_error(f"Failed to save website: {exc}", 500)
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def remove_website(current_user, site_id):
    if not site_id:
        return json_error("Website id is required", 400)

    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor()
        if table_exists(cursor, "website_rules"):
            device_id = get_primary_device_id(current_user)
            if device_id is None:
                return json_error("No active device available", 400)
            cursor.execute(
                "DELETE FROM website_rules WHERE rule_id = %s AND device_id = %s",
                (site_id, device_id),
            )
        else:
            cursor.execute("DELETE FROM site_rules WHERE site_id = %s", (site_id,))
        connection.commit()
        return jsonify({"message": "Rule removed"})
    except Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        return json_error(f"Failed to remove website rule: {exc}", 500)
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def get_site_category_rules(current_user):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        if not table_exists(cursor, "website_category_rules"):
            return jsonify([])
        device_id = get_primary_device_id(current_user)
        if device_id is None:
            return jsonify([])
        cursor.execute(
            """
            SELECT category, rule_type AS rule
            FROM website_category_rules
            WHERE device_id = %s
            ORDER BY category
            """,
            (device_id,),
        )
        return jsonify(cursor.fetchall() or [])
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def update_site_category_rule(current_user):
    data = request.get_json(silent=True) or {}
    category = normalize_name(data.get("category"))
    rule = normalize_identifier(data.get("rule")).lower()

    if not category:
        return json_error("Category is required", 400)
    if rule not in {"allow", "block"}:
        return json_error("Rule must be allow or block", 400)

    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor()
        if not table_exists(cursor, "website_category_rules"):
            return json_error("Category rules table not found", 400)
        device_id = get_primary_device_id(current_user)
        if device_id is None:
            return json_error("No active device available", 400)
        cursor.execute(
            "SELECT rule_id FROM website_category_rules WHERE category = %s AND device_id = %s",
            (category, device_id),
        )
        if cursor.fetchone():
            cursor.execute(
                "UPDATE website_category_rules SET rule_type = %s WHERE category = %s AND device_id = %s",
                (rule, category, device_id),
            )
        else:
            cursor.execute(
                "INSERT INTO website_category_rules (device_id, category, rule_type) VALUES (%s, %s, %s)",
                (device_id, category, rule),
            )
        connection.commit()
        return jsonify({"message": "Category rule saved", "category": category, "rule": rule})
    except Error as exc:
        if connection is not None and connection.is_connected():
            connection.rollback()
        return json_error(f"Failed to save category rule: {exc}", 500)
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def seed_default_website_rules(device_id):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor()

        if not table_exists(cursor, "website_rules"):
            return

        defaults_block = [
            ("youtube.com", "Entertainment", "unproductive"),
            ("instagram.com", "Social Media", "unproductive"),
            ("tiktok.com", "Social Media", "unproductive"),
            ("facebook.com", "Social Media", "unproductive"),
            ("reddit.com", "Social Media", "unproductive"),
        ]
        defaults_allow = [
            ("github.com", "Development", "productive"),
            ("docs.google.com", "Productivity", "productive"),
            ("stackoverflow.com", "Development", "productive"),
            ("wikipedia.org", "Education", "neutral"),
            ("medium.com", "Education", "neutral"),
        ]

        def insert_rule(domain, rule_type):
            cursor.execute(
                "SELECT rule_id FROM website_rules WHERE device_id = %s AND domain = %s",
                (device_id, domain),
            )
            if cursor.fetchone():
                return
            cursor.execute(
                "INSERT INTO website_rules (device_id, domain, rule_type) VALUES (%s, %s, %s)",
                (device_id, domain, rule_type),
            )

        for domain, category, classification in defaults_block:
            insert_rule(domain, "block")
            if table_exists(cursor, "site_catalog"):
                cursor.execute(
                    """
                    INSERT INTO site_catalog (domain, category, classification)
                    VALUES (%s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        category = COALESCE(VALUES(category), category),
                        classification = COALESCE(VALUES(classification), classification)
                    """,
                    (domain, category, classification),
                )

        for domain, category, classification in defaults_allow:
            insert_rule(domain, "allow")
            if table_exists(cursor, "site_catalog"):
                cursor.execute(
                    """
                    INSERT INTO site_catalog (domain, category, classification)
                    VALUES (%s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        category = COALESCE(VALUES(category), category),
                        classification = COALESCE(VALUES(classification), classification)
                    """,
                    (domain, category, classification),
                )

        connection.commit()
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def get_agent_block_rules():
    data = request.get_json(silent=True) or {}
    device_id = data.get("deviceId")
    agent_key = data.get("agentKey") or ""
    tz_offset = normalize_timezone_offset(
        data.get("timezoneOffsetMinutes")
        or data.get("timezone_offset_minutes")
        or data.get("tzOffsetMinutes")
    )
    if not device_id or not agent_key:
        return json_error("deviceId and agentKey are required", 400)

    device = update_device_heartbeat(device_id, agent_key, tz_offset)
    if not device:
        return json_error("Unauthorized device", 401)

    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor()
        blocked_domains = collect_blocked_domains(cursor, device_id)
        allowed_domains = set()

        if table_exists(cursor, "website_rules"):
            cursor.execute(
                """
                SELECT domain
                FROM website_rules
                WHERE device_id = %s
                AND LOWER(rule_type) = 'allow'
                AND domain IS NOT NULL
                """,
                (device_id,),
            )
            allowed_domains.update(row[0] for row in cursor.fetchall() if row and row[0])

        if table_exists(cursor, "site_rules") and table_exists(cursor, "site_catalog"):
            cursor.execute(
                """
                SELECT sc.domain
                FROM site_catalog sc
                JOIN site_rules sr ON sc.id = sr.site_id
                WHERE LOWER(sr.rule) = 'allow'
                AND sc.domain IS NOT NULL
                """,
            )
            allowed_domains.update(row[0] for row in cursor.fetchall() if row and row[0])

        if allowed_domains:
            normalized_allowed = set()
            for domain in allowed_domains:
                normalized = normalize_domain(domain)
                if not normalized:
                    continue
                normalized_allowed.add(normalized)
                if normalized.startswith("www."):
                    normalized_allowed.add(normalized[4:])
                else:
                    normalized_allowed.add(f"www.{normalized}")
            blocked_domains = {d for d in blocked_domains if d not in normalized_allowed}

        return jsonify(
            {
                "blockedDomains": sorted(blocked_domains),
                "count": len(blocked_domains),
                "generatedAt": datetime.datetime.utcnow().isoformat() + "Z",
            }
        )
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def focus_session_active(current_user):
    device_id = get_primary_device_id(current_user)
    if not device_id:
        return json_error("No active device available", 400)

    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        tz_offset_minutes = get_device_timezone_offset(cursor, device_id)
        if tz_offset_minutes is None:
            tz_offset_minutes = get_default_timezone_offset_minutes()
        day_start_utc, day_end_utc, _ = get_local_day_bounds_utc(tz_offset_minutes)
        cursor.execute(
            """
            SELECT session_id, start_time, end_time, status
            FROM focus_sessions
            WHERE device_id = %s AND status = 'running'
            ORDER BY start_time DESC
            LIMIT 1
            """,
            (device_id,),
        )
        active_session = cursor.fetchone()
        cursor.execute(
            """
            SELECT COALESCE(SUM(TIMESTAMPDIFF(
                MINUTE,
                start_time,
                COALESCE(end_time, UTC_TIMESTAMP())
            )), 0) AS total_minutes
            FROM focus_sessions
            WHERE device_id = %s
              AND start_time >= %s
              AND start_time < %s
            """,
            (device_id, day_start_utc, day_end_utc),
        )
        row = cursor.fetchone()
        today_minutes = int(row.get("total_minutes") or 0) if row else 0

        return jsonify(
            {
                "active": bool(active_session),
                "session": {
                    "id": active_session["session_id"],
                    "start_time": active_session["start_time"].isoformat()
                    if active_session.get("start_time")
                    and hasattr(active_session["start_time"], "isoformat")
                    else active_session.get("start_time"),
                    "status": active_session.get("status"),
                }
                if active_session
                else None,
                "today_minutes": today_minutes,
            }
        )
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def focus_session_start(current_user):
    device_id = get_primary_device_id(current_user)
    if not device_id:
        return json_error("No active device available", 400)

    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT session_id, start_time, status
            FROM focus_sessions
            WHERE device_id = %s AND status = 'running'
            ORDER BY start_time DESC
            LIMIT 1
            """,
            (device_id,),
        )
        active_session = cursor.fetchone()
        if active_session:
            return jsonify(
                {
                    "message": "Focus session already running",
                    "session": {
                        "id": active_session["session_id"],
                        "start_time": active_session["start_time"].isoformat()
                        if active_session.get("start_time")
                        and hasattr(active_session["start_time"], "isoformat")
                        else active_session.get("start_time"),
                        "status": active_session.get("status"),
                    },
                }
            )

        cursor.execute(
            """
            INSERT INTO focus_sessions (device_id, start_time, status)
            VALUES (%s, UTC_TIMESTAMP(), 'running')
            """,
            (device_id,),
        )
        connection.commit()
        session_id = cursor.lastrowid
        cursor.execute(
            """
            SELECT session_id, start_time, status
            FROM focus_sessions
            WHERE session_id = %s
            """,
            (session_id,),
        )
        session = cursor.fetchone()
        return jsonify(
            {
                "message": "Focus session started",
                "session": {
                    "id": session["session_id"],
                    "start_time": session["start_time"].isoformat()
                    if session.get("start_time")
                    and hasattr(session["start_time"], "isoformat")
                    else session.get("start_time"),
                    "status": session.get("status"),
                },
            }
        )
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def focus_session_stop(current_user):
    device_id = get_primary_device_id(current_user)
    if not device_id:
        return json_error("No active device available", 400)

    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            SELECT session_id, start_time
            FROM focus_sessions
            WHERE device_id = %s AND status = 'running'
            ORDER BY start_time DESC
            LIMIT 1
            """,
            (device_id,),
        )
        active_session = cursor.fetchone()
        if not active_session:
            return json_error("No active focus session", 400)

        cursor.execute(
            """
            UPDATE focus_sessions
            SET end_time = UTC_TIMESTAMP(), status = 'completed'
            WHERE session_id = %s
            """,
            (active_session["session_id"],),
        )
        connection.commit()
        cursor.execute(
            """
            SELECT session_id, start_time, end_time, status,
                   TIMESTAMPDIFF(MINUTE, start_time, end_time) AS duration_minutes
            FROM focus_sessions
            WHERE session_id = %s
            """,
            (active_session["session_id"],),
        )
        session = cursor.fetchone()
        return jsonify(
            {
                "message": "Focus session stopped",
                "session": {
                    "id": session["session_id"],
                    "start_time": session["start_time"].isoformat()
                    if session.get("start_time")
                    and hasattr(session["start_time"], "isoformat")
                    else session.get("start_time"),
                    "end_time": session["end_time"].isoformat()
                    if session.get("end_time") and hasattr(session["end_time"], "isoformat")
                    else session.get("end_time"),
                    "status": session.get("status"),
                    "duration_minutes": int(session.get("duration_minutes") or 0),
                },
            }
        )
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def table_exists(cursor, table_name):
    cursor.execute(
        """
        SELECT 1
        FROM INFORMATION_SCHEMA.TABLES
        WHERE TABLE_SCHEMA = DATABASE()
        AND TABLE_NAME = %s
        """,
        (table_name,),
    )
    return cursor.fetchone() is not None


def get_table_columns(cursor, table_name):
    cursor.execute(
        """
        SELECT COLUMN_NAME
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
        AND TABLE_NAME = %s
        """,
        (table_name,),
    )
    columns = set()
    for row in cursor.fetchall():
        if isinstance(row, dict):
            value = row.get("COLUMN_NAME")
            if value is None and row:
                value = next(iter(row.values()))
        else:
            value = row[0] if row else None
        if value:
            columns.add(str(value).lower())
    return columns


def pick_column(columns, candidates):
    for candidate in candidates:
        if candidate.lower() in columns:
            return candidate
    return None


def build_insert(cursor, table_name, payload):
    columns = get_table_columns(cursor, table_name)
    filtered = {key: value for key, value in payload.items() if key.lower() in columns}
    if not filtered:
        return None, None
    col_names = ", ".join(filtered.keys())
    placeholders = ", ".join(["%s"] * len(filtered))
    values = list(filtered.values())
    return f"INSERT INTO {table_name} ({col_names}) VALUES ({placeholders})", values


def get_duration_expression(columns):
    duration_column = pick_column(
        columns,
        [
            "duration_seconds",
            "duration_secs",
            "duration_ms",
            "duration_milliseconds",
            "duration_minutes",
            "duration_min",
            "duration",
            "total_minutes",
            "total_seconds",
            "focused_minutes",
            "focused_seconds",
        ],
    )
    if duration_column:
        column_lower = duration_column.lower()
        if "ms" in column_lower:
            return f"{duration_column} / 60000"
        if "sec" in column_lower:
            return f"{duration_column} / 60"
        return duration_column

    start_column = pick_column(
        columns,
        ["start_time", "started_at", "start_at", "session_start", "start_ts"],
    )
    end_column = pick_column(
        columns,
        ["end_time", "ended_at", "end_at", "session_end", "end_ts"],
    )
    if start_column and end_column:
        return f"TIMESTAMPDIFF(MINUTE, {start_column}, {end_column})"

    return None


def get_date_column(columns):
    return pick_column(
        columns,
        [
            "start_time",
            "started_at",
            "start_at",
            "session_start",
            "end_time",
            "ended_at",
            "end_at",
            "created_at",
            "logged_at",
            "timestamp",
        ],
    )


def classify_productivity(value):
    if value is None:
        return None
    if isinstance(value, (int, bool)):
        return bool(value)
    lowered = str(value).strip().lower()
    if lowered in {"1", "true", "yes", "productive", "work", "focus", "education", "learning"}:
        return True
    if lowered in {
        "0",
        "false",
        "no",
        "unproductive",
        "distracting",
        "distraction",
        "social",
        "entertainment",
        "gaming",
        "games",
    }:
        return False
    return None


def build_dashboard_analytics(device_id, period="today", debug=False):
    defaults = {
        "total_focus_time": 0,
        "focus_sessions": 0,
        "streak": 0,
        "efficiency": 0,
        "productive_time": 0,
        "distraction_time": 0,
        "top_distractions": [],
        "top_apps": [],
        "top_sites": [],
        "focus_trend": [],
        "heatmap": [],
        "best_focus_time": {"period": "Unknown", "range": "--:-- - --:--"},
    }

    if not device_id:
        return defaults

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor()

        tz_offset_minutes = get_device_timezone_offset(cursor, device_id)
        if tz_offset_minutes is None:
            tz_offset_minutes = get_default_timezone_offset_minutes()
        day_start_utc, day_end_utc, local_today = get_local_day_bounds_utc(tz_offset_minutes)

        normalized_period = (period or "today").strip().lower()
        if normalized_period not in {"today", "week", "month"}:
            normalized_period = "today"

        if normalized_period == "week":
            range_start_utc = day_start_utc - datetime.timedelta(days=6)
        elif normalized_period == "month":
            range_start_utc = day_start_utc - datetime.timedelta(days=29)
        else:
            range_start_utc = day_start_utc
        analytics_range_start_utc = range_start_utc

        range_end_utc = day_end_utc
        usage_range_start_utc = analytics_range_start_utc
        usage_range_end_utc = range_end_utc

        total_focus_time = 0
        focus_sessions = 0
        focus_trend = []
        streak = 0
        best_focus_time = defaults["best_focus_time"]
        duration_expr = None
        date_column = None

        if table_exists(cursor, "focus_sessions"):
            focus_columns = get_table_columns(cursor, "focus_sessions")
            duration_expr = get_duration_expression(focus_columns)
            date_column = get_date_column(focus_columns)
            start_column = pick_column(
                focus_columns,
                ["start_time", "started_at", "start_at", "session_start", "start_ts"],
            )

            if date_column:
                cursor.execute(
                    f"""
                    SELECT
                        COALESCE(SUM({duration_expr}), 0) AS total_minutes,
                        COUNT(*) AS sessions
                    FROM focus_sessions
                    WHERE device_id = %s
                    AND {date_column} >= %s
                    AND {date_column} < %s
                    """
                    if duration_expr
                    else f"""
                    SELECT 0 AS total_minutes, COUNT(*) AS sessions
                    FROM focus_sessions
                    WHERE device_id = %s
                    AND {date_column} >= %s
                    AND {date_column} < %s
                    """,
                    (device_id, analytics_range_start_utc, range_end_utc),
                )
                row = cursor.fetchone()
                if row:
                    total_focus_time = int(round(row[0] or 0))
                    focus_sessions = int(row[1] or 0)

            if duration_expr and date_column:
                trend_start_utc = day_start_utc - datetime.timedelta(days=6)
                cursor.execute(
                    f"""
                    SELECT {date_column} AS session_start,
                           COALESCE({duration_expr}, 0) AS total_minutes
                    FROM focus_sessions
                    WHERE device_id = %s
                    AND {date_column} >= %s
                    AND {date_column} < %s
                    """,
                    (device_id, trend_start_utc, day_end_utc),
                )
                trend_rows = cursor.fetchall()
                trend_map = {}
                for session_start, minutes in trend_rows or []:
                    if not session_start:
                        continue
                    local_day = (
                        session_start
                        + datetime.timedelta(minutes=tz_offset_minutes or 0)
                    ).date()
                    trend_map[local_day] = trend_map.get(local_day, 0) + int(
                        round(minutes or 0)
                    )
                for offset in range(6, -1, -1):
                    day = local_today - datetime.timedelta(days=offset)
                    focus_trend.append(
                        {
                            "day": calendar.day_abbr[day.weekday()],
                            "time": trend_map.get(day, 0),
                        }
                    )

            if date_column:
                streak_range_start_utc = day_start_utc - datetime.timedelta(days=60)
                cursor.execute(
                    f"""
                    SELECT {date_column} AS session_start
                    FROM focus_sessions
                    WHERE device_id = %s
                    AND {date_column} >= %s
                    """,
                    (device_id, streak_range_start_utc),
                )
                day_set = set()
                for (session_start,) in cursor.fetchall() or []:
                    if not session_start:
                        continue
                    local_day = (
                        session_start
                        + datetime.timedelta(minutes=tz_offset_minutes or 0)
                    ).date()
                    day_set.add(local_day)
                if day_set:
                    current_day = local_today
                    while current_day in day_set:
                        streak += 1
                        current_day -= datetime.timedelta(days=1)

            if start_column:
                best_range_start_utc = analytics_range_start_utc
                cursor.execute(
                    f"""
                    SELECT {start_column} AS session_start
                    FROM focus_sessions
                    WHERE device_id = %s
                    AND {start_column} >= %s
                    AND {start_column} < %s
                    """,
                    (device_id, best_range_start_utc, day_end_utc),
                )
                period_counts = {
                    "Morning": 0,
                    "Afternoon": 0,
                    "Evening": 0,
                    "Night": 0,
                }
                for (session_start,) in cursor.fetchall() or []:
                    if not session_start:
                        continue
                    local_hour = (
                        session_start
                        + datetime.timedelta(minutes=tz_offset_minutes or 0)
                    ).hour
                    sessions = 1
                    if 6 <= local_hour <= 11:
                        period_counts["Morning"] += sessions
                    elif 12 <= local_hour <= 16:
                        period_counts["Afternoon"] += sessions
                    elif 17 <= local_hour <= 20:
                        period_counts["Evening"] += sessions
                    else:
                        period_counts["Night"] += sessions

                if any(period_counts.values()):
                    best_period = max(period_counts, key=period_counts.get)
                    ranges = {
                        "Morning": "06:00-11:59",
                        "Afternoon": "12:00-16:59",
                        "Evening": "17:00-20:59",
                        "Night": "21:00-05:59",
                    }
                    best_focus_time = {
                        "period": best_period,
                        "range": ranges.get(best_period, "--:-- - --:--"),
                    }

        productive_time = 0
        distraction_time = 0
        distraction_map = {}
        app_usage_map = {}
        site_usage_map = {}

        def collect_usage(
            table_name,
            catalog_name,
            usage_name_candidates,
            catalog_display_candidates,
            catalog_join_candidates,
            join_id_candidates,
            usage_map,
        ):
            nonlocal productive_time, distraction_time, distraction_map

            if not table_exists(cursor, table_name):
                return

            usage_columns = get_table_columns(cursor, table_name)
            duration_expr = get_duration_expression(usage_columns)
            if not duration_expr:
                return

            time_column = pick_column(
                usage_columns,
                ["start_time", "started_at", "logged_at", "created_at", "timestamp", "session_start"],
            )
            usage_name_column = pick_column(usage_columns, usage_name_candidates)
            join_id_column = pick_column(usage_columns, join_id_candidates)

            join_clause = ""
            rules_join = ""
            rules_filter = ""
            catalog_columns = set()
            catalog_display_column = None
            catalog_join_column = None
            classification_column = None
            if not table_exists(cursor, catalog_name):
                return
            catalog_columns = get_table_columns(cursor, catalog_name)
            catalog_display_column = pick_column(catalog_columns, catalog_display_candidates)
            catalog_join_column = pick_column(catalog_columns, catalog_join_candidates)
            classification_columns = [
                column
                for column in [
                    "is_productive",
                    "productive",
                    "productivity",
                    "classification",
                    "category",
                ]
                if column in catalog_columns
            ]

            if join_id_column and "id" in catalog_columns:
                join_clause = f"LEFT JOIN {catalog_name} c ON u.{join_id_column} = c.id"
            elif usage_name_column and catalog_join_column:
                join_clause = (
                    f"LEFT JOIN {catalog_name} c ON u.{usage_name_column} = c.{catalog_join_column}"
                )
            if not join_clause:
                return

            # Note: we intentionally do not filter dashboard stats by current block rules.
            # This preserves historical usage visibility even after a site is blocked.

            if catalog_display_column:
                if usage_name_column:
                    name_expr = f"COALESCE(c.{catalog_display_column}, u.{usage_name_column})"
                else:
                    name_expr = f"c.{catalog_display_column}"
            elif usage_name_column:
                name_expr = f"u.{usage_name_column}"
            else:
                name_expr = "'Unknown'"

            if not join_clause or not classification_columns:
                class_expr = "NULL"
            elif len(classification_columns) == 1:
                class_expr = f"c.{classification_columns[0]}"
            else:
                class_expr = "COALESCE(" + ", ".join(
                    f"c.{column}" for column in classification_columns
                ) + ")"

            where_clause = "u.device_id = %s"
            params = [device_id]
            if time_column:
                where_clause += f" AND u.{time_column} >= %s AND u.{time_column} < %s"
                params.extend([usage_range_start_utc, usage_range_end_utc])
            if rules_filter:
                where_clause += rules_filter

            cursor.execute(
                f"""
                SELECT {name_expr} AS item_name,
                       {class_expr} AS class_value,
                       COALESCE(SUM({duration_expr}), 0) AS total_minutes
                FROM {table_name} u
                {join_clause}
                {rules_join}
                WHERE {where_clause}
                GROUP BY item_name, class_value
                """,
                tuple(params),
            )
            for item_name, class_value, total_minutes in cursor.fetchall() or []:
                name_value = (item_name or "").strip()
                lower_name = name_value.lower()
                ignore_names = {
                    "127.0.0.1",
                    "localhost",
                    "block",
                    "com.apple.terminal",
                }
                if not name_value or lower_name in ignore_names:
                    continue
                raw_minutes = float(total_minutes or 0)
                # Avoid dropping short samples (e.g., 30s = 0.5m) due to banker's rounding.
                if raw_minutes > 0 and raw_minutes < 1:
                    minutes = 1
                else:
                    minutes = int(round(raw_minutes))
                if minutes <= 0:
                    continue
                usage_map[name_value or "Unknown"] = usage_map.get(name_value or "Unknown", 0) + minutes
                productivity = classify_productivity(class_value)
                if productivity is True:
                    productive_time += minutes
                elif productivity is False:
                    distraction_time += minutes
                    key = name_value or "Unknown"
                    distraction_map[key] = distraction_map.get(key, 0) + minutes
                else:
                    # Treat uncategorized usage as distraction so it appears in the dashboard.
                    distraction_time += minutes
                    key = name_value or "Uncategorized"
                    distraction_map[key] = distraction_map.get(key, 0) + minutes

        collect_usage(
            "app_usage",
            "app_catalog",
            ["app_identifier", "app_name", "name", "application", "title"],
            ["display_name", "app_name", "name", "title", "app_identifier"],
            ["app_identifier"],
            ["app_id", "application_id", "catalog_id"],
            app_usage_map,
        )
        collect_usage(
            "site_usage",
            "site_catalog",
            ["domain", "site", "url", "host", "name"],
            ["display_name", "domain", "site", "url", "host", "name"],
            ["domain", "host", "url"],
            ["site_id", "website_id", "catalog_id"],
            site_usage_map,
        )

        top_distractions = [
            {"name": name, "time": minutes}
            for name, minutes in sorted(
                distraction_map.items(), key=lambda item: item[1], reverse=True
            )[:5]
        ]

        top_apps = [
            {"name": name, "time": minutes}
            for name, minutes in sorted(
                app_usage_map.items(), key=lambda item: item[1], reverse=True
            )[:7]
        ]

        top_sites = [
            {"name": name, "time": minutes}
            for name, minutes in sorted(
                site_usage_map.items(), key=lambda item: item[1], reverse=True
            )[:4]
        ]

        total_usage = productive_time + distraction_time
        efficiency = int(round((productive_time / total_usage) * 100)) if total_usage else 0

        heatmap = []
        heatmap_days = 28 if normalized_period == "month" else (7 if normalized_period == "week" else 1)
        if duration_expr and date_column:
            heatmap_start_utc = day_start_utc - datetime.timedelta(days=heatmap_days - 1)
            cursor.execute(
                f"""
                SELECT {date_column} AS session_start,
                       COALESCE({duration_expr}, 0) AS total_minutes
                FROM focus_sessions
                WHERE device_id = %s
                AND {date_column} >= %s
                AND {date_column} < %s
                """,
                (device_id, heatmap_start_utc, day_end_utc),
            )
            heatmap_rows = cursor.fetchall()
            heatmap_map = {}
            for session_start, minutes in heatmap_rows or []:
                if not session_start:
                    continue
                local_day = (
                    session_start + datetime.timedelta(minutes=tz_offset_minutes or 0)
                ).date()
                heatmap_map[local_day] = heatmap_map.get(local_day, 0) + int(
                    round(minutes or 0)
                )
            for offset in range(heatmap_days - 1, -1, -1):
                day = local_today - datetime.timedelta(days=offset)
                heatmap.append(
                    {
                        "date": day.isoformat(),
                        "minutes": heatmap_map.get(day, 0),
                    }
                )

        payload = {
            "total_focus_time": total_focus_time,
            "focus_sessions": focus_sessions,
            "streak": streak,
            "efficiency": efficiency,
            "productive_time": productive_time,
            "distraction_time": distraction_time,
            "top_distractions": top_distractions,
            "top_apps": top_apps,
            "top_sites": top_sites,
            "focus_trend": focus_trend,
            "heatmap": heatmap,
            "best_focus_time": best_focus_time,
        }
        if debug:
            payload["debug"] = {
                "device_id": device_id,
                "period": normalized_period,
                "tz_offset_minutes": tz_offset_minutes,
                "range_start_utc": analytics_range_start_utc.isoformat(),
                "range_end_utc": range_end_utc.isoformat(),
                "day_start_utc": day_start_utc.isoformat(),
                "day_end_utc": day_end_utc.isoformat(),
            }
        return payload
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()

def get_user_settings(current_user):
    """Get user settings from existing tables"""
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        
        # Get user profile
        cursor.execute("SELECT id, name, email, created_at FROM users WHERE id = %s", (current_user["id"],))
        user = cursor.fetchone()
        
        # Get devices
        devices = get_active_devices_for_user(current_user["id"])
        
        # Get website blocklist from website_rules
        blocklist = []
        device_id = get_primary_device_id(current_user)
        if device_id and table_exists(cursor, "website_rules"):
            cursor.execute("""
                SELECT rule_id as id, domain as item, 'website' as type
                FROM website_rules
                WHERE device_id = %s AND rule_type = 'block'
            """, (device_id,))
            blocklist = cursor.fetchall()
        
        return jsonify({
            "profile": {
                "name": user.get("name"),
                "email": user.get("email"),
                "memberSince": user["created_at"].isoformat() if user.get("created_at") else None
            },
            "blocklist": blocklist,
            "devices": devices
        })
    finally:
        if cursor: cursor.close()
        if connection and connection.is_connected(): connection.close()


def update_profile(current_user):
    """Update user profile"""
    data = request.get_json(silent=True) or {}
    name = normalize_name(data.get("name"))
    email = normalize_email(data.get("email"))
    
    if not name or not email:
        return json_error("Name and email are required", 400)
    
    if not is_valid_email(email):
        return json_error("Invalid email address", 400)
    
    # Check if email is taken by another user
    existing = get_user_by_email(email)
    if existing and existing["id"] != current_user["id"]:
        return json_error("Email already in use", 409)
    
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor()
        cursor.execute(
            "UPDATE users SET name = %s, email = %s WHERE id = %s",
            (name, email, current_user["id"])
        )
        connection.commit()
        return jsonify({"message": "Profile updated successfully"})
    except Error as e:
        return json_error(f"Failed to update profile: {str(e)}", 500)
    finally:
        if cursor: cursor.close()
        if connection and connection.is_connected(): connection.close()

def change_password(current_user):
    """Change user password"""
    data = request.get_json(silent=True) or {}
    old_password = data.get("oldPassword")
    new_password = data.get("newPassword")
    confirm_password = data.get("confirmPassword")
    
    if not old_password or not new_password or not confirm_password:
        return json_error("All password fields are required", 400)
    
    if new_password != confirm_password:
        return json_error("New passwords do not match", 400)
    
    if len(new_password) < 8:
        return json_error("Password must be at least 8 characters", 400)
    
    # Verify old password
    user = get_user_by_id(current_user["id"])
    if not user or not user.get("password_hash"):
        return json_error("Cannot change password for Google-authenticated account", 400)
    
    if not bcrypt.checkpw(old_password.encode(), user["password_hash"].encode()):
        return json_error("Current password is incorrect", 401)
    
    # Update password
    new_hash = bcrypt.hashpw(new_password.encode(), bcrypt.gensalt()).decode()
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor()
        cursor.execute(
            "UPDATE users SET password_hash = %s WHERE id = %s",
            (new_hash, current_user["id"])
        )
        connection.commit()
        return jsonify({"message": "Password changed successfully"})
    except Error as e:
        return json_error(f"Failed to change password: {str(e)}", 500)
    finally:
        if cursor: cursor.close()
        if connection and connection.is_connected(): connection.close()

def change_password(current_user):
    """Change user password"""
    data = request.get_json(silent=True) or {}
    old_password = data.get("oldPassword")
    new_password = data.get("newPassword")
    confirm_password = data.get("confirmPassword")
    
    if not old_password or not new_password or not confirm_password:
        return json_error("All password fields are required", 400)
    
    if new_password != confirm_password:
        return json_error("New passwords do not match", 400)
    
    if len(new_password) < 8:
        return json_error("Password must be at least 8 characters", 400)
    
    # Verify old password
    user = get_user_by_id(current_user["id"])
    if not user or not user.get("password_hash"):
        return json_error("Cannot change password for Google-authenticated account", 400)
    
    if not bcrypt.checkpw(old_password.encode(), user["password_hash"].encode()):
        return json_error("Current password is incorrect", 401)
    
    # Update password
    new_hash = bcrypt.hashpw(new_password.encode(), bcrypt.gensalt()).decode()
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor()
        cursor.execute(
            "UPDATE users SET password_hash = %s WHERE id = %s",
            (new_hash, current_user["id"])
        )
        connection.commit()
        return jsonify({"message": "Password changed successfully"})
    except Error as e:
        return json_error(f"Failed to change password: {str(e)}", 500)
    finally:
        if cursor: cursor.close()
        if connection and connection.is_connected(): connection.close()


def delete_account(current_user):
    """Permanently delete user account"""
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor()
        
        # Delete user - cascading will handle related tables (devices, invites, etc.)
        cursor.execute("DELETE FROM users WHERE id = %s", (current_user["id"],))
        connection.commit()
        
        return jsonify({"message": "Account deleted successfully"})
    except Error as e:
        return json_error(f"Failed to delete account: {str(e)}", 500)
    finally:
        if cursor: cursor.close()
        if connection and connection.is_connected(): connection.close()

def reset_all_data(current_user):
    """Reset all user data (keep account, delete all rules and usage)"""
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor()
        
        # Get all device IDs for this user
        cursor.execute("SELECT id FROM devices WHERE user_id = %s", (current_user["id"],))
        device_ids = [row[0] for row in cursor.fetchall()]
        
        if device_ids:
            # Delete usage data
            cursor.execute("DELETE FROM app_usage WHERE device_id IN (%s)" % ','.join(['%s'] * len(device_ids)), device_ids)
            cursor.execute("DELETE FROM site_usage WHERE device_id IN (%s)" % ','.join(['%s'] * len(device_ids)), device_ids)
            cursor.execute("DELETE FROM focus_sessions WHERE device_id IN (%s)" % ','.join(['%s'] * len(device_ids)), device_ids)
            cursor.execute("DELETE FROM website_rules WHERE device_id IN (%s)" % ','.join(['%s'] * len(device_ids)), device_ids)
            cursor.execute("DELETE FROM website_category_rules WHERE device_id IN (%s)" % ','.join(['%s'] * len(device_ids)), device_ids)
            
            # Delete devices
            cursor.execute("DELETE FROM devices WHERE user_id = %s", (current_user["id"],))
        
        connection.commit()
        return jsonify({"message": "All data has been reset"})
    except Error as e:
        return json_error(f"Failed to reset data: {str(e)}", 500)
    finally:
        if cursor: cursor.close()
        if connection and connection.is_connected(): connection.close()


def forgot_password():
    data = request.get_json(silent=True) or {}
    email = normalize_email(data.get("email"))

    if not email:
        return json_error("Email is required", 400)

    if not is_valid_email(email):
        return json_error("Enter a valid email address", 400)

    user = get_user_by_email(email)
    generic_message = "If an account exists for that email, a reset link has been sent."

    if not user or not user.get("password_hash"):
        return jsonify({"message": generic_message})

    raw_token = secrets.token_urlsafe(32)
    token_hash = hash_reset_token(raw_token)
    expires_at = datetime.datetime.utcnow() + datetime.timedelta(
        minutes=RESET_TOKEN_EXPIRY_MINUTES
    )
    store_reset_token(user["id"], token_hash, expires_at)

    reset_link = (
        f"{request.url_root.rstrip('/')}/reset-password?token={urllib.parse.quote(raw_token)}"
    )

    response = {"message": generic_message}
    email_sent = False
    if smtp_configured():
        try:
            send_password_reset_email(user["email"], reset_link)
            email_sent = True
        except smtplib.SMTPAuthenticationError as exc:
            current_app.logger.exception("SMTP authentication failed: %s", exc)
            response["debugMessage"] = (
                "Email delivery failed. Check your SMTP username/password. "
                "For Gmail, use a 16-character App Password instead of your normal password."
            )
        except Exception as exc:
            current_app.logger.exception("Failed to send password reset email: %s", exc)
            response["debugMessage"] = (
                "Email delivery failed while contacting the SMTP server. "
                "Use the local reset link below while developing."
            )

    if not email_sent and current_app.debug:
        response["resetLink"] = reset_link
        response["debugMessage"] = response.get(
            "debugMessage",
            "Email delivery is not configured. Use the local reset link below.",
        )

    return jsonify(response)


def reset_password():
    data = request.get_json(silent=True) or {}
    token = data.get("token") or ""
    password = data.get("password") or ""
    confirm_password = data.get("confirmPassword") or ""

    if not token or not password or not confirm_password:
        return json_error("All fields are required", 400)

    if len(password) < 8:
        return json_error("Password must be at least 8 characters", 400)

    if not password_has_letters_and_numbers(password):
        return json_error("Password must contain letters and numbers", 400)

    if password != confirm_password:
        return json_error("Passwords do not match", 400)

    reset_record = get_valid_reset_token(hash_reset_token(token))
    if not reset_record:
        return json_error("This reset link is invalid or has expired", 400)

    hashed_password = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
    update_password(reset_record["user_id"], hashed_password)

    return jsonify({"message": "Password reset successful. Please sign in."})
