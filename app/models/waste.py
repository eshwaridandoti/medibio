import uuid
from datetime import datetime

from app.config.constants import PRIORITIES, WASTE_CATEGORIES, WASTE_STATUS
from app.extensions.database import IST, get_db, parse_dt, parse_id
from app.models.user import User

SELECT_WITH_USERS = (
    "*,"
    "facility_user:users!wastes_facility_id_fkey(*),"
    "collector_user:users!wastes_collected_by_fkey(*),"
    "disposer_user:users!wastes_disposed_by_fkey(*),"
    "processor_user:users!wastes_processing_facility_fkey(*)"
)


class Waste:
    """Supabase-backed biomedical waste batch model."""

    def __init__(
        self,
        category: str | None = None,
        quantity: float | None = None,
        facility_id=None,
        status: str = "CREATED",
        storage_location: str | None = None,
        collected_by=None,
        disposed_by=None,
        disposal_method: str | None = None,
        issue_type: str | None = None,
        remarks: str | None = None,
        created_at: datetime | None = None,
        batch_code: str | None = None,
        subcategory: str | None = None,
        unit: str = "kg",
        priority: str = "NORMAL",
        collection_requested_at: datetime | None = None,
        collected_at: datetime | None = None,
        transport_started_at: datetime | None = None,
        arrived_at: datetime | None = None,
        processed_at: datetime | None = None,
        recycled_quantity: float = 0.0,
        treated_quantity: float = 0.0,
        disposed_quantity: float = 0.0,
        processing_facility=None,
        proof_files: list[str] | None = None,
        updated_at: datetime | None = None,
        id: int | None = None,
        _user_cache: dict[str, User | None] | None = None,
    ):
        self.id = id
        self.category = category
        self.quantity = quantity
        self.status = status
        self.storage_location = storage_location
        self.disposal_method = disposal_method
        self.issue_type = issue_type
        self.remarks = remarks
        self.created_at = created_at or datetime.now(IST)
        self.batch_code = batch_code
        self.subcategory = subcategory
        self.unit = unit
        self.priority = priority
        self.collection_requested_at = collection_requested_at
        self.collected_at = collected_at
        self.transport_started_at = transport_started_at
        self.arrived_at = arrived_at
        self.processed_at = processed_at
        self.recycled_quantity = recycled_quantity
        self.treated_quantity = treated_quantity
        self.disposed_quantity = disposed_quantity
        self.proof_files = list(proof_files) if proof_files is not None else []
        self.updated_at = updated_at or datetime.now(IST)

        self._user_cache: dict[str, User | None] = _user_cache or {}
        self._facility_id = None
        self._collected_by = None
        self._disposed_by = None
        self._processing_facility = None

        self.facility_id = facility_id
        self.collected_by = collected_by
        self.disposed_by = disposed_by
        self.processing_facility = processing_facility

    def _get_related_user(self, attr: str, cache_key: str) -> User | None:
        if cache_key in self._user_cache:
            return self._user_cache[cache_key]
        uid = getattr(self, attr)
        if uid is None:
            return None
        user = User.get_by_id(uid)
        self._user_cache[cache_key] = user
        return user

    def _set_related_user(self, attr: str, cache_key: str, value):
        if hasattr(value, "_get_current_object"):
            value = value._get_current_object()
        if isinstance(value, User):
            setattr(self, attr, value.id)
            self._user_cache[cache_key] = value
        else:
            setattr(self, attr, parse_id(value))
            self._user_cache.pop(cache_key, None)

    @property
    def facility_id(self) -> User | None:
        return self._get_related_user("_facility_id", "facility_user")

    @facility_id.setter
    def facility_id(self, value):
        self._set_related_user("_facility_id", "facility_user", value)

    @property
    def collected_by(self) -> User | None:
        return self._get_related_user("_collected_by", "collector_user")

    @collected_by.setter
    def collected_by(self, value):
        self._set_related_user("_collected_by", "collector_user", value)

    @property
    def disposed_by(self) -> User | None:
        return self._get_related_user("_disposed_by", "disposer_user")

    @disposed_by.setter
    def disposed_by(self, value):
        self._set_related_user("_disposed_by", "disposer_user", value)

    @property
    def processing_facility(self) -> User | None:
        return self._get_related_user("_processing_facility", "processor_user")

    @processing_facility.setter
    def processing_facility(self, value):
        self._set_related_user("_processing_facility", "processor_user", value)

    def save(self):
        if self.category not in WASTE_CATEGORIES:
            raise ValueError(f"Invalid waste category: {self.category}")
        if self.status not in WASTE_STATUS:
            raise ValueError(f"Invalid waste status: {self.status}")
        if self.priority not in PRIORITIES:
            raise ValueError(f"Invalid priority: {self.priority}")

        if not self.batch_code:
            year = datetime.now(IST).year
            short_id = str(uuid.uuid4()).split("-")[0].upper()
            self.batch_code = f"MB-WST-{year}-{short_id}"

        self.updated_at = datetime.now(IST)

        payload = {
            "batch_code": self.batch_code,
            "category": self.category,
            "subcategory": self.subcategory,
            "quantity": float(self.quantity),
            "unit": self.unit,
            "priority": self.priority,
            "status": self.status,
            "storage_location": self.storage_location,
            "facility_id": self._facility_id,
            "collected_by": self._collected_by,
            "disposed_by": self._disposed_by,
            "processing_facility": self._processing_facility,
            "disposal_method": self.disposal_method,
            "issue_type": self.issue_type,
            "remarks": self.remarks,
            "recycled_quantity": float(self.recycled_quantity or 0.0),
            "treated_quantity": float(self.treated_quantity or 0.0),
            "disposed_quantity": float(self.disposed_quantity or 0.0),
            "proof_files": self.proof_files or [],
            "collection_requested_at": (
                self.collection_requested_at.isoformat()
                if self.collection_requested_at
                else None
            ),
            "collected_at": self.collected_at.isoformat() if self.collected_at else None,
            "transport_started_at": (
                self.transport_started_at.isoformat()
                if self.transport_started_at
                else None
            ),
            "arrived_at": self.arrived_at.isoformat() if self.arrived_at else None,
            "processed_at": self.processed_at.isoformat() if self.processed_at else None,
            "updated_at": self.updated_at.isoformat(),
        }

        db = get_db()
        if self.id is None:
            res = db.table("wastes").insert(payload).execute()
        else:
            res = db.table("wastes").update(payload).eq("id", self.id).execute()

        if res.data:
            row = res.data[0]
            self.id = row["id"]
            self.created_at = parse_dt(row.get("created_at"))
            self.updated_at = parse_dt(row.get("updated_at"))
        return self

    def update_fields(self, **fields):
        for key, value in fields.items():
            setattr(self, key, value)
        return self.save()

    @classmethod
    def from_row(cls, row: dict | None):
        if not row:
            return None

        cache: dict[str, User | None] = {}
        for key in ("facility_user", "collector_user", "disposer_user", "processor_user"):
            if key in row:
                cache[key] = User.from_row(row.get(key))

        obj = cls(
            id=row["id"],
            batch_code=row.get("batch_code"),
            category=row.get("category"),
            subcategory=row.get("subcategory"),
            quantity=row.get("quantity"),
            unit=row.get("unit", "kg"),
            priority=row.get("priority", "NORMAL"),
            status=row.get("status", "CREATED"),
            storage_location=row.get("storage_location"),
            facility_id=row.get("facility_id"),
            collected_by=row.get("collected_by"),
            disposed_by=row.get("disposed_by"),
            processing_facility=row.get("processing_facility"),
            disposal_method=row.get("disposal_method"),
            issue_type=row.get("issue_type"),
            remarks=row.get("remarks"),
            recycled_quantity=row.get("recycled_quantity", 0.0),
            treated_quantity=row.get("treated_quantity", 0.0),
            disposed_quantity=row.get("disposed_quantity", 0.0),
            proof_files=row.get("proof_files") or [],
            collection_requested_at=parse_dt(row.get("collection_requested_at")),
            collected_at=parse_dt(row.get("collected_at")),
            transport_started_at=parse_dt(row.get("transport_started_at")),
            arrived_at=parse_dt(row.get("arrived_at")),
            processed_at=parse_dt(row.get("processed_at")),
            created_at=parse_dt(row.get("created_at")),
            updated_at=parse_dt(row.get("updated_at")),
            _user_cache=cache,
        )
        # Re-apply preloaded cache because __init__ setter pops cache when assigning raw IDs
        obj._user_cache.update(cache)
        return obj

    @classmethod
    def get_by_id(cls, wid, status: str | None = None):
        parsed_id = parse_id(wid)
        if parsed_id is None:
            return None
        query = get_db().table("wastes").select(SELECT_WITH_USERS).eq("id", parsed_id)
        if status is not None:
            query = query.eq("status", status)
        res = query.limit(1).execute()
        return cls.from_row(res.data[0]) if res.data else None

    @classmethod
    def find(
        cls,
        facility_id=None,
        status: str | None = None,
        statuses: list[str] | None = None,
        disposed_by=None,
        collected_by=None,
        created_at_gte: datetime | None = None,
        created_at_lt: datetime | None = None,
        order_desc: bool = True,
        limit: int | None = None,
    ) -> list["Waste"]:
        query = get_db().table("wastes").select(SELECT_WITH_USERS)

        fac_id = parse_id(facility_id)
        if facility_id is not None and fac_id is not None:
            query = query.eq("facility_id", fac_id)

        col_id = parse_id(collected_by)
        if collected_by is not None and col_id is not None:
            query = query.eq("collected_by", col_id)

        disp_id = parse_id(disposed_by)
        if disposed_by is not None and disp_id is not None:
            query = query.eq("disposed_by", disp_id)

        if statuses is not None:
            query = query.in_("status", statuses)
        elif status is not None:
            query = query.eq("status", status)

        if created_at_gte is not None:
            query = query.gte("created_at", created_at_gte.isoformat())
        if created_at_lt is not None:
            query = query.lt("created_at", created_at_lt.isoformat())

        query = query.order("created_at", desc=order_desc)
        if limit is not None:
            query = query.limit(limit)

        res = query.execute()
        return [cls.from_row(row) for row in (res.data or [])]

    @classmethod
    def count(cls, status: str | None = None, created_at_gte: datetime | None = None) -> int:
        query = get_db().table("wastes").select("id", count="exact")
        if status is not None:
            query = query.eq("status", status)
        if created_at_gte is not None:
            query = query.gte("created_at", created_at_gte.isoformat())
        res = query.limit(1).execute()
        return res.count or 0
