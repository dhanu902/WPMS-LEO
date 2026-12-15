import hmac

from flask import Flask, current_app
from flask_cors import CORS
from flask_limiter.errors import RateLimitExceeded
from flask_wtf.csrf import CSRFError
from sqlalchemy import create_engine, event
from sqlalchemy.orm import scoped_session, sessionmaker

from .audit import install_audit_listener
from .cli import register_cli
from .config import get_config
from .extensions import csrf, limiter, login_manager
from .models.base import Base  # noqa: F401  (kept for callers importing from app)
from .models.user import User
from .routes import (
    admin_user_bp, auth_bp, chemical_bp, customer_bp, health_bp, process_bp, vendor_bp,
    style_bp, grn_bp, lookup_bp, production_lot_bp,
)
from .security.permissions import enforce_access_policy
from .utils.responses import error_response


def create_app(config_name: str = None) -> Flask:
    """Application factory for the Washing Plant Management System.

    ``config_name`` (or FLASK_ENV) must be development, testing or
    production; anything else raises ValueError.
    """
    config = get_config(config_name)

    app = Flask(__name__)
    app.config.from_object(config)

    CORS(
        app,
        resources={r"/api/*": {"origins": app.config.get("CORS_ORIGIN")}},
        supports_credentials=True,
    )

    # -- Database ------------------------------------------------------------
    engine = create_engine(
        app.config["SQLALCHEMY_DATABASE_URI"], **app.config.get("SQLALCHEMY_ENGINE_OPTIONS", {})
    )
    if engine.dialect.name == "sqlite":
        # SQLite ignores foreign keys unless asked; enforce them so tests see
        # the same RESTRICT / composite-key behaviour as MySQL.
        @event.listens_for(engine, "connect")
        def _sqlite_foreign_keys(dbapi_connection, _record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    install_audit_listener(session_factory)
    db_session = scoped_session(session_factory)

    app.extensions["sqlalchemy_engine"] = engine
    app.extensions["sqlalchemy_session"] = db_session

    @app.teardown_appcontext
    def shutdown_session(exception=None):
        db_session.remove()

    # -- Authentication ------------------------------------------------------
    login_manager.init_app(app)
    login_manager.session_protection = "strong"

    @login_manager.user_loader
    def load_user(session_user_id: str):
        try:
            raw_id, fingerprint = str(session_user_id).split(":", 1)
            user_id = int(raw_id)
        except (TypeError, ValueError):
            return None
        # current_app (not a closure): correct even when several apps exist.
        user = current_app.extensions["sqlalchemy_session"]().get(User, user_id)
        if user is None or not user.is_active:
            return None
        if not hmac.compare_digest(user.session_fingerprint(), fingerprint):
            return None  # password changed since this session was created
        return user

    @login_manager.unauthorized_handler
    def unauthorized():
        return error_response(message="Authentication required", status_code=401, code="AUTH_REQUIRED")

    # Access gate runs BEFORE CSRF validation so anonymous callers get 401.
    app.before_request(enforce_access_policy)
    csrf.init_app(app)
    limiter.init_app(app)

    # -- Routes --------------------------------------------------------------
    for bp in (health_bp, auth_bp, customer_bp, vendor_bp, chemical_bp, process_bp, admin_user_bp,
               style_bp, grn_bp, lookup_bp, production_lot_bp):
        app.register_blueprint(bp)

    register_cli(app)

    # -- Error handlers ------------------------------------------------------
    @app.errorhandler(CSRFError)
    def handle_csrf_error(e):
        return error_response(
            message="Security token missing or invalid. Please refresh the page and try again.",
            status_code=400,
            code="CSRF_FAILED",
        )

    @app.errorhandler(RateLimitExceeded)
    def handle_rate_limit(e):
        return error_response(
            message="Too many failed attempts. Please wait a few minutes and try again.",
            status_code=429,
            code="RATE_LIMITED",
        )

    @app.errorhandler(404)
    def handle_not_found(e):
        return error_response(message="Resource not found", status_code=404)

    @app.errorhandler(405)
    def handle_method_not_allowed(e):
        return error_response(message="HTTP Method not allowed", status_code=405)

    @app.errorhandler(500)
    def handle_internal_server_error(e):
        return error_response(message="An internal server error occurred", status_code=500)

    return app
