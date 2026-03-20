from flask import Blueprint, g

from controllers.auth_controller import (
    agent_heartbeat,
    add_website,
    dashboard,
    focus_session_active,
    focus_session_start,
    focus_session_stop,
    forgot_password,
    get_websites,
    get_site_category_rules,
    get_agent_block_rules,
    get_primary_device_credentials,
    get_device_invite_details,
    get_device_invite_status,
    get_google_config,
    get_extension_bootstrap,
    google_auth,
    log_usage,
    login,
    register_agent,
    remove_website,
    reset_password,
    send_device_invite,
    signup,
    update_site_category_rule,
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


@auth_bp.route("/api/agent/rules", methods=["POST"])
def agent_rules_route():
    return get_agent_block_rules()


@auth_bp.route("/api/usage/log", methods=["POST"])
def log_usage_route():
    return log_usage()


@auth_bp.route("/api/dashboard", methods=["GET"])
@token_required
def dashboard_route():
    return dashboard(g.current_user)


@auth_bp.route("/api/devices/primary-credentials", methods=["GET"])
@token_required
def primary_device_credentials_route():
    return get_primary_device_credentials(g.current_user)


@auth_bp.route("/api/extension/bootstrap", methods=["GET"])
def extension_bootstrap_route():
    return get_extension_bootstrap()


@auth_bp.route("/get_websites", methods=["GET"])
@token_required
def get_websites_route():
    return get_websites(g.current_user)


@auth_bp.route("/add_website", methods=["POST"])
@token_required
def add_website_route():
    return add_website(g.current_user)


@auth_bp.route("/remove_website/<int:site_id>", methods=["DELETE"])
@token_required
def remove_website_route(site_id):
    return remove_website(g.current_user, site_id)


@auth_bp.route("/site_category_rules", methods=["GET"])
@token_required
def site_category_rules_route():
    return get_site_category_rules(g.current_user)


@auth_bp.route("/site_category_rules", methods=["POST"])
@token_required
def update_site_category_rules_route():
    return update_site_category_rule(g.current_user)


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
