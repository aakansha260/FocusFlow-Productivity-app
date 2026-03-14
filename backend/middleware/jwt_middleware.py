from functools import wraps

import jwt
from flask import current_app, g, jsonify, request

from controllers.auth_controller import get_user_by_id


def token_required(function):
    @wraps(function)
    def decorated(*args, **kwargs):
        auth_header = request.headers.get("Authorization", "")

        if not auth_header.startswith("Bearer "):
            return jsonify({"message": "Authorization token is missing"}), 401

        token = auth_header.split(" ", 1)[1].strip()

        try:
            payload = jwt.decode(
                token,
                current_app.config["JWT_SECRET_KEY"],
                algorithms=["HS256"],
            )
            user_id = payload.get("user_id")
            current_user = get_user_by_id(user_id)
            if not current_user:
                return jsonify({"message": "Invalid token"}), 401
            g.current_user = current_user
        except jwt.ExpiredSignatureError:
            return jsonify({"message": "Token has expired"}), 401
        except jwt.InvalidTokenError:
            return jsonify({"message": "Invalid token"}), 401

        return function(*args, **kwargs)

    return decorated
