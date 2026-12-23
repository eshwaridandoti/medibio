from functools import wraps
from flask import abort, jsonify, request
from flask_login import current_user

from app.config.constants import ACCOUNT_STATUS


def _deny(message: str, status_code: int = 403):
    if "/api/" in request.path or request.accept_mimetypes.best == "application/json":
        return jsonify({"success": False, "message": message}), status_code
    abort(status_code)


def role_required(*roles):
    """Require an active authenticated user with one of the specified roles."""
    def wrapper(fn):
        @wraps(fn)
        def decorated(*args, **kwargs):
            if not current_user.is_authenticated or not current_user.is_active:
                return _deny("Unauthorized", 403)
            if current_user.role not in roles:
                return _deny("Forbidden", 403)
            return fn(*args, **kwargs)

        return decorated

    return wrapper


def approved_required(fn):
    """Require the authenticated user's account to be approved (ACTIVE)."""
    @wraps(fn)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_active:
            return _deny("Unauthorized", 403)
        if current_user.status != ACCOUNT_STATUS[1]:
            msg = (
                "Account was rejected by civic authority"
                if current_user.status == ACCOUNT_STATUS[2]
                else "Account is pending civic approval"
            )
            return _deny(msg, 403)
        return fn(*args, **kwargs)

    return decorated
