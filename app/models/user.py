from datetime import datetime
from flask_login import UserMixin
from postgrest.exceptions import APIError
from werkzeug.security import check_password_hash, generate_password_hash

from app.config.constants import ACCOUNT_STATUS
from app.config.roles import Roles
from app.extensions.database import IST, get_db, parse_dt, parse_id


class ValidationError(ValueError):
    """Raised when a model fails domain validation."""


class DuplicateEmailError(Exception):
    """Raised when attempting to register an already existing email."""


class User(UserMixin):
    """Supabase-backed user model with single-admin enforcement."""

    def __init__(
        self,
        email: str,
        role: str,
        password_hash: str = "",
        is_active: bool = True,
        status: str = ACCOUNT_STATUS[0],
        details: dict | None = None,
        created_at: datetime | None = None,
        id: int | None = None,
    ):
        self.id = id
        self.email = email
        self.password_hash = password_hash
        self.role = role
        self._is_active = bool(is_active)
        self.status = status
        self.details = dict(details) if details is not None else {}
        self.created_at = created_at or datetime.now(IST)

    @property
    def is_active(self) -> bool:
        return self._is_active

    @is_active.setter
    def is_active(self, value: bool):
        self._is_active = bool(value)

    def get_id(self):
        return str(self.id) if self.id is not None else None

    def __getitem__(self, key):
        return getattr(self, key)

    def __setitem__(self, key, value):
        setattr(self, key, value)

    def set_password(self, password: str):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def clean(self):
        """Validate role, status, and enforce that at most one civic admin exists."""
        if not self.email:
            raise ValidationError("Email is required")
        if self.role not in Roles.ALL:
            raise ValidationError(f"Invalid role: {self.role}")
        if self.status not in ACCOUNT_STATUS:
            raise ValidationError(f"Invalid status: {self.status}")

        if self.role == Roles.CIVIC:
            existing_admin = User.get_single_admin()
            if existing_admin and existing_admin.id != self.id:
                raise ValidationError("Only one admin account is allowed")

    def save(self):
        self.email = self.email.strip().lower()
        self.clean()

        payload = {
            "email": self.email,
            "password_hash": self.password_hash,
            "role": self.role,
            "is_active": self._is_active,
            "status": self.status,
            "details": self.details or {},
        }

        db = get_db()
        try:
            if self.id is None:
                res = db.table("users").insert(payload).execute()
            else:
                res = db.table("users").update(payload).eq("id", self.id).execute()
        except APIError as exc:
            msg = str(exc)
            if exc.code == "23505" or "duplicate key" in msg.lower():
                if "users_single_civic_admin_idx" in msg:
                    raise ValidationError("Only one admin account is allowed") from exc
                raise DuplicateEmailError("Email already registered") from exc
            raise

        if res.data:
            row = res.data[0]
            self.id = row["id"]
            self.created_at = parse_dt(row.get("created_at"))
        return self

    @classmethod
    def from_row(cls, row: dict | None):
        if not row:
            return None
        return cls(
            id=row["id"],
            email=row["email"],
            password_hash=row["password_hash"],
            role=row["role"],
            is_active=row.get("is_active", True),
            status=row.get("status", ACCOUNT_STATUS[0]),
            details=row.get("details") or {},
            created_at=parse_dt(row.get("created_at")),
        )

    @classmethod
    def get_by_id(cls, uid, role: str | None = None):
        parsed_id = parse_id(uid)
        if parsed_id is None:
            return None
        query = get_db().table("users").select("*").eq("id", parsed_id)
        if role is not None:
            query = query.eq("role", role)
        res = query.limit(1).execute()
        return cls.from_row(res.data[0]) if res.data else None

    @classmethod
    def get_by_email(cls, email: str):
        res = (
            get_db()
            .table("users")
            .select("*")
            .eq("email", email.strip().lower())
            .limit(1)
            .execute()
        )
        return cls.from_row(res.data[0]) if res.data else None

    @classmethod
    def get_single_admin(cls):
        res = (
            get_db()
            .table("users")
            .select("*")
            .eq("role", Roles.CIVIC)
            .limit(1)
            .execute()
        )
        return cls.from_row(res.data[0]) if res.data else None

    @classmethod
    def count(cls, role: str | None = None, status: str | None = None) -> int:
        query = get_db().table("users").select("id", count="exact")
        if role is not None:
            query = query.eq("role", role)
        if status is not None:
            query = query.eq("status", status)
        res = query.limit(1).execute()
        return res.count or 0

    @classmethod
    def find(cls, roles: list[str] | None = None, status: str | None = None) -> list["User"]:
        query = get_db().table("users").select("*")
        if roles is not None:
            query = query.in_("role", roles)
        if status is not None:
            query = query.eq("status", status)
        res = query.order("created_at", desc=True).execute()
        return [cls.from_row(row) for row in (res.data or [])]
