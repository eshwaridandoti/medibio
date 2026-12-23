import os
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import current_app
from supabase import Client, create_client

IST = ZoneInfo("Asia/Kolkata")
_supabase_client: Client | None = None


def init_db(app):
    """Initialize the Supabase client from Flask app configuration."""
    global _supabase_client

    url = app.config.get("SUPABASE_URL")
    key = app.config.get("SUPABASE_KEY")
    if not url or not key:
        raise RuntimeError(
            "SUPABASE_URL and SUPABASE_KEY must be configured in environment variables."
        )

    _supabase_client = create_client(url, key)
    return _supabase_client


def get_db() -> Client:
    """Return the active Supabase client, initializing from current_app if needed."""
    global _supabase_client
    if _supabase_client is None:
        return init_db(current_app)
    return _supabase_client


def parse_dt(value):
    """Parse an ISO-8601 timestamp string or datetime into a datetime object."""
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def parse_id(value) -> int | None:
    """Convert a string/int ID or model object to an integer primary key, or None."""
    if value is None:
        return None
    if hasattr(value, "id"):
        value = value.id
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def ensure_single_admin():
    """Create the sole civic admin account if none exists yet."""
    from app.config.constants import ACCOUNT_STATUS
    from app.config.roles import Roles
    from app.models.user import User

    if User.get_single_admin() is not None:
        return

    admin_email = os.getenv("ADMIN_EMAIL", "civic@mail.com").strip().lower()
    admin_password = os.getenv("ADMIN_PASSWORD", "admin")

    admin = User(
        email=admin_email,
        role=Roles.CIVIC,
        status=ACCOUNT_STATUS[1],
        details={"name": "Civic Authority Admin"},
    )
    admin.set_password(admin_password)
    admin.save()
