import os
from io import BytesIO
from pathlib import Path
import stat
import urllib.parse
import zipfile

from flask import Flask, abort, jsonify, request, send_file, send_from_directory,g
from flask_cors import CORS
from middleware.jwt_middleware import token_required
from controllers.auth_controller import (
    get_user_settings,
    update_profile,
    change_password,
    delete_account,
    reset_all_data,
    get_websites,
    add_website,
    remove_website
)

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
AGENT_DIR = BASE_DIR / "agent"
ENV_FILE = BASE_DIR / ".env"


def load_env_file():
    if not ENV_FILE.exists():
        return

    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue

        key, value = stripped.split("=", 1)
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        os.environ.setdefault(key, value)


load_env_file()

from database.db_connection import init_schema_if_missing
from routes.auth_routes import auth_bp


def build_invite_link(raw_token, host_url):
    if not raw_token:
        return ""
    return f"{host_url.rstrip('/')}/device-invite?token={urllib.parse.quote(raw_token)}"


def add_text_file_to_zip(archive, filename, contents, executable=False):
    info = zipfile.ZipInfo(filename)
    info.compress_type = zipfile.ZIP_DEFLATED
    permissions = stat.S_IFREG | (0o755 if executable else 0o644)
    info.external_attr = permissions << 16
    archive.writestr(info, contents)


def add_file_to_zip(archive, source_path, archive_path, executable=None):
    permissions = 0o755 if executable else 0o644
    if executable is None:
        permissions = 0o755 if os.access(source_path, os.X_OK) else 0o644

    info = zipfile.ZipInfo(archive_path)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = (stat.S_IFREG | permissions) << 16
    info.date_time = (2026, 1, 1, 0, 0, 0)
    info.create_system = 3
    archive.writestr(info, Path(source_path).read_bytes())


def create_app():
    app = Flask(
        __name__,
        static_folder=str(FRONTEND_DIR),
        static_url_path="",
    )
    app.config["JWT_SECRET_KEY"] = os.environ.get(
        "JWT_SECRET_KEY",
        "focusflow-dev-secret-key-change-me-2026",
    )
    app.config["GOOGLE_CLIENT_ID"] = os.environ.get("GOOGLE_CLIENT_ID", "")

    CORS(app)
    init_schema_if_missing()
    app.register_blueprint(auth_bp)

    @app.route("/")
    def home():
        return send_from_directory(app.static_folder, "pages/signup.html")

    @app.route("/dashboard")
    def dashboard_page():
        return send_from_directory(app.static_folder, "pages/dashboard.html")

    @app.route("/forgot-password")
    def forgot_password_page():
        return send_from_directory(app.static_folder, "pages/forgot-password.html")

    @app.route("/reset-password")
    def reset_password_page():
        return send_from_directory(app.static_folder, "pages/reset-password.html")

    @app.route("/add-device")
    def add_device_page():
        return send_from_directory(app.static_folder, "pages/add-device.html")

    @app.route("/device-invite")
    def device_invite_page():
        return send_from_directory(app.static_folder, "pages/device-invite.html")

    @app.route("/focus")
    def focus_page():
        return send_from_directory(app.static_folder, "pages/focusmode.html")

    @app.route("/app-rules")
    def app_rules_page():
        return send_from_directory(app.static_folder, "pages/apprules.html")

    @app.route("/web-rules")
    def web_rules_page():
        return send_from_directory(app.static_folder, "pages/siterules.html")

    @app.route("/analytics")
    def analytics_page():
        return send_from_directory(app.static_folder, "pages/analytics.html")

    @app.route("/downloads/focusflow-agent.py")
    def download_agent():
        return send_from_directory(
            str(AGENT_DIR),
            "focusflow_agent.py",
            as_attachment=True,
            download_name="focusflow-agent.py",
        )

    @app.route("/downloads/chrome-extension")
    def download_chrome_extension():
        extension_zip = BASE_DIR / "chrome_extension.zip"
        if not extension_zip.exists():
            abort(404)
        return send_file(
            extension_zip,
            as_attachment=True,
            download_name="focusflow-chrome-extension.zip",
        )
    
    @app.route("/settings")
    def settings_page():
        return send_from_directory(app.static_folder, "pages/settings.html")

    @app.route("/downloads/focusflow-agent/macos")
    def download_agent_macos():
        mac_binary = AGENT_DIR / "dist" / "FocusFlowAgent-macos"
        if not mac_binary.exists():
            abort(404)
        invite_link = build_invite_link(request.args.get("token", ""), request.host_url)
        app_name = "FocusFlow Agent.app"
        launcher_script = "\n".join(
            [
                "#!/bin/bash",
                'SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"',
                f'exec "$SCRIPT_DIR/../Resources/FocusFlowAgent-macos" "{invite_link}"',
                "",
            ]
        )
        info_plist = "\n".join(
            [
                '<?xml version="1.0" encoding="UTF-8"?>',
                '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">',
                '<plist version="1.0">',
                "<dict>",
                "  <key>CFBundleDisplayName</key>",
                "  <string>FocusFlow Agent</string>",
                "  <key>CFBundleExecutable</key>",
                "  <string>FocusFlowAgent</string>",
                "  <key>CFBundleIdentifier</key>",
                "  <string>com.focusflow.agent</string>",
                "  <key>CFBundleName</key>",
                "  <string>FocusFlow Agent</string>",
                "  <key>CFBundlePackageType</key>",
                "  <string>APPL</string>",
                "  <key>CFBundleShortVersionString</key>",
                "  <string>0.1.0</string>",
                "  <key>CFBundleVersion</key>",
                "  <string>1</string>",
                "  <key>LSMinimumSystemVersion</key>",
                "  <string>11.0</string>",
                "</dict>",
                "</plist>",
                "",
            ]
        )
        archive_buffer = BytesIO()
        with zipfile.ZipFile(archive_buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            add_text_file_to_zip(
                archive,
                f"{app_name}/Contents/Info.plist",
                info_plist,
            )
            add_text_file_to_zip(
                archive,
                f"{app_name}/Contents/MacOS/FocusFlowAgent",
                launcher_script,
                executable=True,
            )
            add_file_to_zip(
                archive,
                mac_binary,
                f"{app_name}/Contents/Resources/FocusFlowAgent-macos",
                executable=True,
            )
        archive_buffer.seek(0)
        return send_file(
            archive_buffer,
            as_attachment=True,
            download_name="FocusFlowAgent-macos.zip",
            mimetype="application/zip",
        )

    @app.route("/downloads/focusflow-agent/windows")
    def download_agent_windows():
        windows_binary = AGENT_DIR / "dist" / "FocusFlowAgent-win.exe"
        if not windows_binary.exists():
            abort(404)
        invite_link = build_invite_link(request.args.get("token", ""), request.host_url)
        launcher_script = "\r\n".join(
            [
                "@echo off",
                "set SCRIPT_DIR=%~dp0",
                f'"%SCRIPT_DIR%FocusFlowAgent-win.exe" "{invite_link}"',
                "pause",
                "",
            ]
        )
        archive_buffer = BytesIO()
        with zipfile.ZipFile(archive_buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            add_file_to_zip(
                archive,
                windows_binary,
                "FocusFlowAgent-win.exe",
                executable=True,
            )
            add_text_file_to_zip(
                archive,
                "Launch FocusFlow Agent.bat",
                launcher_script,
            )
        archive_buffer.seek(0)
        return send_file(
            archive_buffer,
            as_attachment=True,
            download_name="FocusFlowAgent-windows.zip",
            mimetype="application/zip",
        )

    @app.route("/Images/<path:filename>")
    def images(filename):
        return send_from_directory(str(BASE_DIR / "Images"), filename)

    @app.route("/health")
    def health():
        return jsonify({"message": "FocusFlow backend is running"})
    
    # Add these routes to your app.py, after your existing routes like /app-rules, /web-rules, etc.

    @app.route("/api/settings", methods=["GET"])
    @token_required
    def settings_get():
        return get_user_settings(g.current_user)

    @app.route("/api/settings/profile", methods=["PUT"])
    @token_required
    def settings_update_profile():
        return update_profile(g.current_user)

    @app.route("/api/settings/password", methods=["POST"])
    @token_required
    def settings_change_password():
        return change_password(g.current_user)

    @app.route("/api/settings/account", methods=["DELETE"])
    @token_required
    def settings_delete_account():
        return delete_account(g.current_user)

    @app.route("/api/settings/reset", methods=["POST"])
    @token_required
    def settings_reset_data():
        return reset_all_data(g.current_user)
    
    @app.route("/api/websites", methods=["GET"])
    @token_required
    def websites_get():
        return get_websites(g.current_user)

    @app.route("/api/websites", methods=["POST"])
    @token_required
    def websites_add():
        return add_website(g.current_user)

    @app.route("/api/websites/<int:website_id>", methods=["DELETE"])
    @token_required
    def websites_delete(website_id):
        return remove_website(g.current_user, website_id)

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=True)
