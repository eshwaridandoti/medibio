import logging
import os
from zoneinfo import ZoneInfo

from flask import Flask, jsonify, redirect, render_template, request, url_for
from flask_login import current_user
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.middleware.proxy_fix import ProxyFix

from app.config.env import load_env

load_env()

from app.config.settings import CONFIG_BY_NAME, ProductionConfig
from app.extensions.database import ensure_single_admin, init_db
from app.extensions.login_manager import login_manager

csrf = CSRFProtect()


def _wants_json() -> bool:
    return (
        "/api/" in request.path
        or request.accept_mimetypes.best == "application/json"
    )


def create_app(config_name: str | None = None, init_admin: bool = True):
    load_env()

    env_name = (config_name or os.getenv("APP_ENV", "production")).strip().lower()
    config_cls = CONFIG_BY_NAME.get(env_name, ProductionConfig)

    app = Flask(__name__)
    app.config.from_object(config_cls)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    log_level = logging.DEBUG if app.config.get("DEBUG") else logging.INFO
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    if not app.config.get("SECRET_KEY"):
        if env_name == "production":
            raise RuntimeError("SECRET_KEY must be set in production.")
        app.config["SECRET_KEY"] = os.urandom(32).hex()

    init_db(app)
    if init_admin and not app.config.get("TESTING"):
        ensure_single_admin()

    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"

    from app.routes.auth import auth_bp
    from app.routes.civic import civic_bp
    from app.routes.collector import collector_bp
    from app.routes.disposal import disposal_bp
    from app.routes.facility import facility_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(civic_bp)
    app.register_blueprint(facility_bp)
    app.register_blueprint(collector_bp)
    app.register_blueprint(disposal_bp)

    UTC = ZoneInfo("UTC")
    IST = ZoneInfo("Asia/Kolkata")

    def to_ist(dt):
        if not dt:
            return ""
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(IST)

    def datetime_format(value, fmt="%d/%m/%Y %I:%M %p"):
        if not value:
            return ""
        return value.strftime(fmt)

    app.jinja_env.filters["to_ist"] = to_ist
    app.jinja_env.filters["datetime_format"] = datetime_format

    @app.get("/")
    def index():
        if current_user.is_authenticated:
            return redirect(url_for("auth.post_login"))
        return redirect(url_for("auth.login"))

    @app.get("/health")
    def health():
        return jsonify({"status": "ok"}), 200

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        return response

    @app.errorhandler(CSRFError)
    def handle_csrf_error(e):
        if _wants_json():
            return jsonify({"success": False, "message": e.description}), 400
        return (
            render_template(
                "errors/error.html",
                code=400,
                title="Session Expired",
                message="Security token validation failed. Please refresh and try again.",
            ),
            400,
        )

    @app.errorhandler(403)
    def forbidden(e):
        if _wants_json():
            return jsonify({"success": False, "message": "Forbidden"}), 403
        return (
            render_template(
                "errors/error.html",
                code=403,
                title="Access Restricted",
                message="You do not have permission to view this page.",
            ),
            403,
        )

    @app.errorhandler(404)
    def page_not_found(e):
        if _wants_json():
            return jsonify({"success": False, "message": "Not found"}), 404
        if current_user.is_authenticated:
            return (
                render_template(
                    "errors/error.html",
                    code=404,
                    title="Page Not Found",
                    message="The page you requested does not exist.",
                ),
                404,
            )
        return redirect(url_for("auth.login"))

    @app.errorhandler(500)
    def internal_error(e):
        app.logger.exception("Unhandled server error: %s", e)
        if _wants_json():
            return jsonify({"success": False, "message": "Internal server error"}), 500
        return (
            render_template(
                "errors/error.html",
                code=500,
                title="Server Error",
                message="Something went wrong while processing your request.",
            ),
            500,
        )

    return app
