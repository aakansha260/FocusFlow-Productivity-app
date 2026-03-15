import calendar
import datetime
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


def is_valid_email(email):
    return bool(EMAIL_REGEX.match(email))


def password_has_letters_and_numbers(password):
    return bool(re.search(r"[A-Za-z]", password)) and bool(re.search(r"\d", password))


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


def update_device_heartbeat(device_id, agent_key):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """
            UPDATE devices
            SET last_seen_at = UTC_TIMESTAMP()
            WHERE id = %s AND agent_key = %s
            """,
            (device_id, agent_key),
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

    if not device_id or not agent_key:
        return json_error("deviceId and agentKey are required", 400)

    device = update_device_heartbeat(device_id, agent_key)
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


def dashboard(current_user):
    devices = get_active_devices_for_user(current_user["id"])
    analytics = build_dashboard_analytics(devices[0]["id"] if devices else None)
    return jsonify(
        {
            "message": "Welcome to your dashboard",
            "requiresDeviceSetup": len(devices) == 0,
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
            **analytics,
        }
    )


def get_primary_device_id(current_user):
    devices = get_active_devices_for_user(current_user["id"])
    return devices[0]["id"] if devices else None


def focus_session_active(current_user):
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
              AND start_time >= UTC_DATE()
              AND start_time < UTC_DATE() + INTERVAL 1 DAY
            """,
            (device_id,),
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
    return {row[0].lower() for row in cursor.fetchall()}


def pick_column(columns, candidates):
    for candidate in candidates:
        if candidate.lower() in columns:
            return candidate
    return None


def get_duration_expression(columns):
    duration_column = pick_column(
        columns,
        [
            "duration_minutes",
            "duration_min",
            "duration_seconds",
            "duration_secs",
            "duration_ms",
            "duration_milliseconds",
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


def build_dashboard_analytics(device_id):
    defaults = {
        "total_focus_time": 0,
        "focus_sessions": 0,
        "streak": 0,
        "efficiency": 0,
        "productive_time": 0,
        "distraction_time": 0,
        "top_distractions": [],
        "focus_trend": [],
        "best_focus_time": {"period": "Unknown", "range": "--:-- - --:--"},
    }

    if not device_id:
        return defaults

    connection = None
    cursor = None

    try:
        connection = get_db_connection()
        cursor = connection.cursor()

        total_focus_time = 0
        focus_sessions = 0
        focus_trend = []
        streak = 0
        best_focus_time = defaults["best_focus_time"]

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
                    AND {date_column} >= UTC_DATE()
                    AND {date_column} < UTC_DATE() + INTERVAL 1 DAY
                    """
                    if duration_expr
                    else f"""
                    SELECT 0 AS total_minutes, COUNT(*) AS sessions
                    FROM focus_sessions
                    WHERE device_id = %s
                    AND {date_column} >= UTC_DATE()
                    AND {date_column} < UTC_DATE() + INTERVAL 1 DAY
                    """,
                    (device_id,),
                )
                row = cursor.fetchone()
                if row:
                    total_focus_time = int(round(row[0] or 0))
                    focus_sessions = int(row[1] or 0)

            if duration_expr and date_column:
                cursor.execute(
                    f"""
                    SELECT DATE({date_column}) AS session_day,
                           COALESCE(SUM({duration_expr}), 0) AS total_minutes
                    FROM focus_sessions
                    WHERE device_id = %s
                    AND {date_column} >= UTC_DATE() - INTERVAL 6 DAY
                    GROUP BY DATE({date_column})
                    ORDER BY DATE({date_column})
                    """,
                    (device_id,),
                )
                trend_rows = cursor.fetchall()
                trend_map = {
                    row[0]: int(round(row[1] or 0)) for row in (trend_rows or []) if row[0]
                }
                today = datetime.datetime.utcnow().date()
                for offset in range(6, -1, -1):
                    day = today - datetime.timedelta(days=offset)
                    focus_trend.append(
                        {
                            "day": calendar.day_abbr[day.weekday()],
                            "time": trend_map.get(day, 0),
                        }
                    )

            if date_column:
                cursor.execute(
                    f"""
                    SELECT DISTINCT DATE({date_column}) AS session_day
                    FROM focus_sessions
                    WHERE device_id = %s
                    AND {date_column} >= UTC_DATE() - INTERVAL 60 DAY
                    ORDER BY session_day DESC
                    """,
                    (device_id,),
                )
                days = [row[0] for row in cursor.fetchall() if row and row[0]]
                day_set = set(days)
                today = datetime.datetime.utcnow().date()
                while today in day_set:
                    streak += 1
                    today -= datetime.timedelta(days=1)

            if start_column:
                cursor.execute(
                    f"""
                    SELECT HOUR({start_column}) AS session_hour, COUNT(*) AS sessions
                    FROM focus_sessions
                    WHERE device_id = %s
                    AND {start_column} >= UTC_DATE() - INTERVAL 30 DAY
                    GROUP BY session_hour
                    """,
                    (device_id,),
                )
                hour_counts = cursor.fetchall() or []
                period_counts = {
                    "Morning": 0,
                    "Afternoon": 0,
                    "Evening": 0,
                    "Night": 0,
                }
                for hour_value, sessions_count in hour_counts:
                    hour = int(hour_value or 0)
                    sessions = int(sessions_count or 0)
                    if 6 <= hour <= 11:
                        period_counts["Morning"] += sessions
                    elif 12 <= hour <= 16:
                        period_counts["Afternoon"] += sessions
                    elif 17 <= hour <= 20:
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

        def collect_usage(
            table_name,
            catalog_name,
            usage_name_candidates,
            catalog_display_candidates,
            catalog_join_candidates,
            join_id_candidates,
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
            catalog_columns = set()
            catalog_display_column = None
            catalog_join_column = None
            classification_column = None
            if table_exists(cursor, catalog_name):
                catalog_columns = get_table_columns(cursor, catalog_name)
                catalog_display_column = pick_column(catalog_columns, catalog_display_candidates)
                catalog_join_column = pick_column(catalog_columns, catalog_join_candidates)
                classification_column = pick_column(
                    catalog_columns,
                    ["is_productive", "productive", "productivity", "classification", "category"],
                )

                if join_id_column and "id" in catalog_columns:
                    join_clause = f"LEFT JOIN {catalog_name} c ON u.{join_id_column} = c.id"
                elif usage_name_column and catalog_join_column:
                    join_clause = (
                        f"LEFT JOIN {catalog_name} c ON u.{usage_name_column} = c.{catalog_join_column}"
                    )

            if catalog_display_column:
                if usage_name_column:
                    name_expr = f"COALESCE(c.{catalog_display_column}, u.{usage_name_column})"
                else:
                    name_expr = f"c.{catalog_display_column}"
            elif usage_name_column:
                name_expr = f"u.{usage_name_column}"
            else:
                name_expr = "'Unknown'"

            class_expr = f"c.{classification_column}" if classification_column and join_clause else "NULL"

            where_clause = "u.device_id = %s"
            if time_column:
                where_clause += f" AND u.{time_column} >= UTC_DATE() AND u.{time_column} < UTC_DATE() + INTERVAL 1 DAY"

            cursor.execute(
                f"""
                SELECT {name_expr} AS item_name,
                       {class_expr} AS class_value,
                       COALESCE(SUM({duration_expr}), 0) AS total_minutes
                FROM {table_name} u
                {join_clause}
                WHERE {where_clause}
                GROUP BY item_name, class_value
                """,
                (device_id,),
            )
            for item_name, class_value, total_minutes in cursor.fetchall() or []:
                minutes = int(round(total_minutes or 0))
                if minutes <= 0:
                    continue
                productivity = classify_productivity(class_value)
                if productivity is True:
                    productive_time += minutes
                elif productivity is False:
                    distraction_time += minutes
                    key = item_name or "Unknown"
                    distraction_map[key] = distraction_map.get(key, 0) + minutes

        collect_usage(
            "app_usage",
            "app_catalog",
            ["app_identifier", "app_name", "name", "application", "title"],
            ["display_name", "app_name", "name", "title", "app_identifier"],
            ["app_identifier"],
            ["app_id", "application_id", "catalog_id"],
        )
        collect_usage(
            "site_usage",
            "site_catalog",
            ["domain", "site", "url", "host", "name"],
            ["display_name", "domain", "site", "url", "host", "name"],
            ["domain", "host", "url"],
            ["site_id", "website_id", "catalog_id"],
        )

        top_distractions = [
            {"name": name, "time": minutes}
            for name, minutes in sorted(
                distraction_map.items(), key=lambda item: item[1], reverse=True
            )[:5]
        ]

        total_usage = productive_time + distraction_time
        efficiency = int(round((productive_time / total_usage) * 100)) if total_usage else 0

        return {
            "total_focus_time": total_focus_time,
            "focus_sessions": focus_sessions,
            "streak": streak,
            "efficiency": efficiency,
            "productive_time": productive_time,
            "distraction_time": distraction_time,
            "top_distractions": top_distractions,
            "focus_trend": focus_trend,
            "best_focus_time": best_focus_time,
        }
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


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
