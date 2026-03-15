from flask import Blueprint, g

from controllers.auth_controller import (
    agent_heartbeat,
    dashboard,
    focus_session_active,
    focus_session_start,
    focus_session_stop,
    forgot_password,
    get_device_invite_details,
    get_device_invite_status,
    get_google_config,
    google_auth,
    login,
    register_agent,
    reset_password,
    send_device_invite,
    signup,
)
from middleware.jwt_middleware import token_required


auth_bp = Blueprint("auth_bp", __name__)


@auth_bp.route("/api/signup", methods=["POST"])
def signup_route():
    return signup()


@auth_bp.route("/api/login", methods=["POST"])
def login_route():
    return login()


@auth_bp.route("/api/forgot-password", methods=["POST"])
def forgot_password_route():
    return forgot_password()


@auth_bp.route("/api/reset-password", methods=["POST"])
def reset_password_route():
    return reset_password()


@auth_bp.route("/auth/google", methods=["POST"])
def google_auth_route():
    return google_auth()


@auth_bp.route("/api/auth/config", methods=["GET"])
def google_config_route():
    return get_google_config()


@auth_bp.route("/api/devices/invite", methods=["POST"])
@token_required
def send_device_invite_route():
    return send_device_invite(g.current_user)


@auth_bp.route("/api/device-invite", methods=["GET"])
def get_device_invite_details_route():
    return get_device_invite_details()


@auth_bp.route("/api/device-invite/complete", methods=["POST"])
def register_agent_route():
    return register_agent()


@auth_bp.route("/api/device-invite/status", methods=["GET"])
def get_device_invite_status_route():
    return get_device_invite_status()


@auth_bp.route("/api/agent/heartbeat", methods=["POST"])
def agent_heartbeat_route():
    return agent_heartbeat()


@auth_bp.route("/api/dashboard", methods=["GET"])
@token_required
def dashboard_route():
    return dashboard(g.current_user)


@auth_bp.route("/api/focus-sessions/active", methods=["GET"])
@token_required
def focus_session_active_route():
    return focus_session_active(g.current_user)


@auth_bp.route("/api/focus-sessions/start", methods=["POST"])
@token_required
def focus_session_start_route():
    return focus_session_start(g.current_user)


@auth_bp.route("/api/focus-sessions/stop", methods=["POST"])
@token_required
def focus_session_stop_route():
    return focus_session_stop(g.current_user)
