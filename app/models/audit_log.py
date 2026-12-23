from datetime import datetime

from app.extensions.database import IST, get_db, parse_dt, parse_id


class AuditLog:
    """Supabase-backed audit log model."""

    def __init__(
        self,
        action: str,
        actor_role: str,
        actor_id=None,
        target_type: str | None = None,
        target_id: str | None = None,
        message: str | None = None,
        created_at: datetime | None = None,
        id: int | None = None,
    ):
        self.id = id
        self.action = action
        self.actor_role = actor_role
        self.actor_id = parse_id(actor_id)
        self.target_type = target_type
        self.target_id = target_id
        self.message = message
        self.created_at = created_at or datetime.now(IST)

    def save(self):
        payload = {
            "action": self.action,
            "actor_role": self.actor_role,
            "actor_id": self.actor_id,
            "target_type": self.target_type,
            "target_id": self.target_id,
            "message": self.message,
        }
        res = get_db().table("audit_logs").insert(payload).execute()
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
            action=row["action"],
            actor_role=row["actor_role"],
            actor_id=row.get("actor_id"),
            target_type=row.get("target_type"),
            target_id=row.get("target_id"),
            message=row.get("message"),
            created_at=parse_dt(row.get("created_at")),
        )

    @classmethod
    def recent(cls, limit: int = 50) -> list["AuditLog"]:
        res = (
            get_db()
            .table("audit_logs")
            .select("*")
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
        )
        return [cls.from_row(row) for row in (res.data or [])]
