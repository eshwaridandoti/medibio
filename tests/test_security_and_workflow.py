import re
from datetime import datetime
from types import SimpleNamespace

import pytest

from app import create_app
from app.config.constants import ACCOUNT_STATUS
from app.config.roles import Roles
from app.extensions.database import IST
from app.models.audit_log import AuditLog
from app.models.user import DuplicateEmailError, User, ValidationError
from app.models.waste import Waste


class InMemoryStore:
    """Lightweight in-memory store mocking Supabase models for deterministic tests."""

    def __init__(self):
        self.users = {}
        self.wastes = {}
        self.audit_logs = []
        self._user_seq = 1
        self._waste_seq = 1

    def install(self, monkeypatch):
        store = self

        def fake_user_save(self_user):
            self_user.email = self_user.email.strip().lower()
            self_user.clean()
            for uid, existing in store.users.items():
                if existing.email == self_user.email and uid != self_user.id:
                    raise DuplicateEmailError("Email already registered")
            if self_user.id is None:
                self_user.id = store._user_seq
                store._user_seq += 1
            store.users[self_user.id] = self_user
            return self_user

        monkeypatch.setattr(User, "save", fake_user_save)
        monkeypatch.setattr(
            User,
            "get_by_id",
            classmethod(
                lambda cls, uid, role=None: (
                    u
                    if (
                        uid is not None
                        and str(uid).isdigit()
                        and (u := store.users.get(int(uid))) is not None
                        and (role is None or u.role == role)
                    )
                    else None
                )
            ),
        )
        monkeypatch.setattr(
            User,
            "get_by_email",
            classmethod(
                lambda cls, email: next(
                    (
                        u
                        for u in store.users.values()
                        if u.email == email.strip().lower()
                    ),
                    None,
                )
            ),
        )
        monkeypatch.setattr(
            User,
            "get_single_admin",
            classmethod(
                lambda cls: next(
                    (u for u in store.users.values() if u.role == Roles.CIVIC), None
                )
            ),
        )
        monkeypatch.setattr(
            User,
            "count",
            classmethod(
                lambda cls, role=None, status=None: sum(
                    1
                    for u in store.users.values()
                    if (role is None or u.role == role)
                    and (status is None or u.status == status)
                )
            ),
        )
        monkeypatch.setattr(
            User,
            "find",
            classmethod(
                lambda cls, roles=None, status=None: [
                    u
                    for u in store.users.values()
                    if (roles is None or u.role in roles)
                    and (status is None or u.status == status)
                ]
            ),
        )

        def fake_waste_save(self_waste):
            if not self_waste.batch_code:
                self_waste.batch_code = f"MB-WST-TEST-{store._waste_seq}"
            if self_waste.id is None:
                self_waste.id = store._waste_seq
                store._waste_seq += 1
            self_waste.updated_at = datetime.now(IST)
            store.wastes[self_waste.id] = self_waste
            return self_waste

        monkeypatch.setattr(Waste, "save", fake_waste_save)
        monkeypatch.setattr(
            Waste,
            "get_by_id",
            classmethod(
                lambda cls, wid, status=None: (
                    w
                    if (
                        wid is not None
                        and str(wid).isdigit()
                        and (w := store.wastes.get(int(wid))) is not None
                        and (status is None or w.status == status)
                    )
                    else None
                )
            ),
        )
        monkeypatch.setattr(
            Waste,
            "find",
            classmethod(
                lambda cls, facility_id=None, status=None, statuses=None, disposed_by=None, collected_by=None, created_at_gte=None, created_at_lt=None, order_desc=True, limit=None: [
                    w
                    for w in store.wastes.values()
                    if (facility_id is None or w._facility_id == int(facility_id))
                    and (statuses is None or w.status in statuses)
                    and (status is None or statuses is not None or w.status == status)
                    and (disposed_by is None or w._disposed_by == int(disposed_by))
                    and (collected_by is None or w._collected_by == int(collected_by))
                ][:limit]
            ),
        )
        monkeypatch.setattr(
            Waste,
            "count",
            classmethod(
                lambda cls, status=None, created_at_gte=None: sum(
                    1
                    for w in store.wastes.values()
                    if (status is None or w.status == status)
                )
            ),
        )

        def fake_audit_save(self_log):
            self_log.id = len(store.audit_logs) + 1
            store.audit_logs.append(self_log)
            return self_log

        monkeypatch.setattr(AuditLog, "save", fake_audit_save)
        monkeypatch.setattr(
            AuditLog,
            "recent",
            classmethod(lambda cls, limit=50: list(reversed(store.audit_logs))[:limit]),
        )


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_KEY", "test-secret-key")
    monkeypatch.setenv("SECRET_KEY", "test-flask-secret")
    monkeypatch.setattr("app.init_db", lambda app: SimpleNamespace())

    store = InMemoryStore()
    store.install(monkeypatch)

    app = create_app("testing", init_admin=False)
    with app.test_client() as c:
        yield c


def _extract_csrf(html_bytes: bytes) -> str:
    text = html_bytes.decode("utf-8")
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', text)
    if not match:
        match = re.search(r'name="csrf-token"\s+content="([^"]+)"', text)
    assert match, "CSRF token not found in HTML"
    return match.group(1)


def _create_user(email: str, password: str, role: str, status: str = "ACTIVE", details=None):
    user = User(email=email, role=role, status=status, details=details or {})
    user.set_password(password)
    return user.save()


def _login(client, email: str, password: str):
    page = client.get("/auth/login")
    token = _extract_csrf(page.data)
    return client.post(
        "/auth/login",
        data={"email": email, "password": password, "csrf_token": token},
        follow_redirects=False,
    )


def test_health_and_security_headers(client):
    root_res = client.get("/", follow_redirects=False)
    assert root_res.status_code == 302
    assert "/auth/login" in root_res.location

    res = client.get("/health")
    assert res.status_code == 200
    assert res.get_json() == {"status": "ok"}
    assert res.headers["X-Content-Type-Options"] == "nosniff"
    assert res.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert res.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"


def test_production_requires_secret_key(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_KEY", "test-secret-key")
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.setattr("app.config.settings.ProductionConfig.SECRET_KEY", None)
    monkeypatch.setattr("app.init_db", lambda app: SimpleNamespace())

    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app("production", init_admin=False)


def test_csrf_required_on_posts(client):
    res = client.post(
        "/auth/login",
        data={"email": "nobody@mail.com", "password": "secret"},
    )
    assert res.status_code == 400


def test_single_admin_and_hidden_registration(client):
    _create_user("civic@mail.com", "admin123", Roles.CIVIC)

    reg_page = client.get("/auth/register")
    assert reg_page.status_code == 200
    assert b'value="civic"' not in reg_page.data

    token = _extract_csrf(reg_page.data)
    bad_reg = client.post(
        "/auth/register",
        data={
            "email": "attacker@mail.com",
            "password": "password123",
            "role": Roles.CIVIC,
            "csrf_token": token,
        },
    )
    assert bad_reg.status_code == 400

    with pytest.raises(ValidationError, match="Only one admin"):
        _create_user("second_admin@mail.com", "admin123", Roles.CIVIC)


def test_rbac_approval_and_waste_lifecycle(client):
    admin = _create_user("civic@mail.com", "admin123", Roles.CIVIC)
    facility = _create_user(
        "fac@mail.com",
        "pass123",
        Roles.FACILITY,
        status=ACCOUNT_STATUS[0],
        details={"facility_name": "City Clinic"},
    )
    collector = _create_user(
        "col@mail.com",
        "pass123",
        Roles.COLLECTOR,
        status=ACCOUNT_STATUS[1],
        details={"agency_name": "CleanHaul"},
    )
    disposal = _create_user(
        "disp@mail.com",
        "pass123",
        Roles.DISPOSAL,
        status=ACCOUNT_STATUS[1],
        details={"unit_name": "SafeBurn"},
    )
    rejected = _create_user(
        "rej@mail.com",
        "pass123",
        Roles.FACILITY,
        status=ACCOUNT_STATUS[2],
    )

    # Rejected user cannot log in
    rej_res = _login(client, rejected.email, "pass123")
    assert rej_res.status_code == 403

    # Pending facility can log in and view dashboard, but cannot generate waste
    assert _login(client, facility.email, "pass123").status_code == 302
    dash_res = client.get("/facility/dashboard")
    assert dash_res.status_code == 200
    csrf_tok = _extract_csrf(dash_res.data)

    # Facility cannot access other role dashboards or admin APIs
    forbidden_res = client.get("/civic/dashboard")
    assert forbidden_res.status_code == 403
    assert b"Access Restricted" in forbidden_res.data
    assert client.get("/disposal/dashboard").status_code == 403
    assert client.get("/facility/profile/setup").status_code == 200

    unapproved_gen = client.post(
        "/facility/api/generate_waste",
        json={"category": "YELLOW", "quantity": 4.0, "storage_location": "Bay 1"},
        headers={"X-CSRFToken": csrf_tok},
    )
    assert unapproved_gen.status_code == 403

    # Civic admin approves facility
    assert _login(client, admin.email, "admin123").status_code == 302
    root_admin = client.get("/", follow_redirects=True)
    assert root_admin.status_code == 200
    assert b"Civic Authority Control Room" in root_admin.data
    civic_dash = client.get("/civic/dashboard")
    admin_csrf = _extract_csrf(civic_dash.data)
    approve_res = client.post(
        f"/civic/api/approve_user/{facility.id}",
        headers={"X-CSRFToken": admin_csrf},
    )
    assert approve_res.status_code == 200
    assert facility.status == ACCOUNT_STATUS[1]

    # Approved facility generates waste (and invalid inputs return 400)
    assert _login(client, facility.email, "pass123").status_code == 302
    fac_csrf = _extract_csrf(client.get("/facility/dashboard").data)

    bad_qty = client.post(
        "/facility/api/generate_waste",
        json={"category": "YELLOW", "quantity": -2, "storage_location": "Bay 1"},
        headers={"X-CSRFToken": fac_csrf},
    )
    assert bad_qty.status_code == 400

    gen_res = client.post(
        "/facility/api/generate_waste",
        json={"category": "YELLOW", "quantity": 12.5, "storage_location": "Bay 1"},
        headers={"X-CSRFToken": fac_csrf},
    )
    assert gen_res.status_code == 201
    waste_id = gen_res.get_json()["waste_id"]

    # Disposal cannot dispose pending waste before collection (409)
    assert _login(client, disposal.email, "pass123").status_code == 302
    disp_csrf = _extract_csrf(client.get("/disposal/dashboard").data)
    premature_disp = client.post(
        f"/disposal/api/mark_disposed/{waste_id}",
        json={"method": "Incineration"},
        headers={"X-CSRFToken": disp_csrf},
    )
    assert premature_disp.status_code == 409

    # Collector collects waste, and cannot collect twice
    assert _login(client, collector.email, "pass123").status_code == 302
    col_csrf = _extract_csrf(client.get("/collector/dashboard").data)
    col_res = client.post(
        f"/collector/api/collect_waste/{waste_id}",
        headers={"X-CSRFToken": col_csrf},
    )
    assert col_res.status_code == 200

    dup_col = client.post(
        f"/collector/api/collect_waste/{waste_id}",
        headers={"X-CSRFToken": col_csrf},
    )
    assert dup_col.status_code == 409

    # Disposal verifies and marks collected waste as disposed
    assert _login(client, disposal.email, "pass123").status_code == 302
    disp_csrf = _extract_csrf(client.get("/disposal/dashboard").data)
    ver_res = client.get(f"/disposal/api/verify_waste/{waste_id}")
    assert ver_res.status_code == 200
    assert ver_res.get_json()["waste"]["facility"] == "City Clinic"

    disp_res = client.post(
        f"/disposal/api/mark_disposed/{waste_id}",
        json={"method": "Autoclave"},
        headers={"X-CSRFToken": disp_csrf},
    )
    assert disp_res.status_code == 200


def test_cpcb_rule_engine_dispatch_48h_and_reports(client):
    from datetime import timedelta
    from app.config.cpcb_rules import compute_48h_sla, resolve_cpcb_rule

    # 1. CPCB Rule Engine item-to-color mapping
    sharp_rule = resolve_cpcb_rule(waste_item="needles")
    assert sharp_rule["category"] == "WHITE"
    assert "translucent" in sharp_rule["container"].lower()
    assert resolve_cpcb_rule(waste_item="iv_tubes")["category"] == "RED"
    assert resolve_cpcb_rule(waste_item="broken_glassware")["category"] == "BLUE"
    assert resolve_cpcb_rule(waste_item="soiled_dressings")["category"] == "YELLOW"

    admin = _create_user("civic@mail.com", "admin123", Roles.CIVIC)
    facility = _create_user(
        "fac@mail.com",
        "pass123",
        Roles.FACILITY,
        status=ACCOUNT_STATUS[1],
        details={"facility_name": "City Clinic"},
    )
    collector_1 = _create_user(
        "col1@mail.com",
        "pass123",
        Roles.COLLECTOR,
        status=ACCOUNT_STATUS[1],
        details={"agency_name": "AlphaHaul"},
    )
    collector_2 = _create_user(
        "col2@mail.com",
        "pass123",
        Roles.COLLECTOR,
        status=ACCOUNT_STATUS[1],
        details={"agency_name": "BetaHaul"},
    )
    disposal = _create_user(
        "disp@mail.com",
        "pass123",
        Roles.DISPOSAL,
        status=ACCOUNT_STATUS[1],
        details={"unit_name": "SafeBurn"},
    )

    # 2. Facility logs clinical item 'needles' without manual category -> rule engine maps WHITE
    assert _login(client, facility.email, "pass123").status_code == 302
    fac_csrf = _extract_csrf(client.get("/facility/dashboard").data)
    gen_res = client.post(
        "/facility/api/generate_waste",
        json={"waste_item": "needles", "quantity": 3.5, "storage_location": "Sharps Room"},
        headers={"X-CSRFToken": fac_csrf},
    )
    assert gen_res.status_code == 201
    payload = gen_res.get_json()
    assert payload["category"] == "WHITE"
    assert "Needles" in payload["subcategory"]
    waste_id = payload["waste_id"]

    # Backdate created_at by 50 hours to verify 48h overdue alert
    waste_obj = Waste.get_by_id(waste_id)
    waste_obj.created_at = datetime.now(IST) - timedelta(hours=50)
    assert compute_48h_sla(waste_obj)["sla_state"] == "OVERDUE"

    fac_dash = client.get("/facility/dashboard")
    assert b"48-Hour Statutory Limit Exceeded" in fac_dash.data

    # 3. Civic Admin assigns collector_1 (Pending -> Assigned)
    assert _login(client, admin.email, "admin123").status_code == 302
    civic_dash = client.get("/civic/dashboard")
    assert b"48-Hour Statutory Alert" in civic_dash.data
    admin_csrf = _extract_csrf(civic_dash.data)

    assign_res = client.post(
        f"/civic/api/assign_waste/{waste_id}",
        json={"collector_id": collector_1.id},
        headers={"X-CSRFToken": admin_csrf},
    )
    assert assign_res.status_code == 200
    assert waste_obj.status == "assigned"

    # 4. Wrong collector (collector_2) is blocked from collecting assigned batch (403)
    assert _login(client, collector_2.email, "pass123").status_code == 302
    c2_csrf = _extract_csrf(client.get("/collector/dashboard").data)
    wrong_col = client.post(
        f"/collector/api/collect_waste/{waste_id}",
        headers={"X-CSRFToken": c2_csrf},
    )
    assert wrong_col.status_code == 403

    # Assigned collector (collector_1) collects batch (Assigned -> Collected)
    assert _login(client, collector_1.email, "pass123").status_code == 302
    c1_csrf = _extract_csrf(client.get("/collector/dashboard").data)
    ok_col = client.post(
        f"/collector/api/collect_waste/{waste_id}",
        headers={"X-CSRFToken": c1_csrf},
    )
    assert ok_col.status_code == 200
    assert waste_obj.status == "collected"

    # Disposal marks collected -> disposed
    assert _login(client, disposal.email, "pass123").status_code == 302
    d_csrf = _extract_csrf(client.get("/disposal/dashboard").data)
    assert (
        client.post(
            f"/disposal/api/mark_disposed/{waste_id}",
            json={"method": "Autoclaving"},
            headers={"X-CSRFToken": d_csrf},
        ).status_code
        == 200
    )

    # 5. Monthly CSV & PDF compliance reports (Civic & Facility)
    assert _login(client, admin.email, "admin123").status_code == 302
    csv_res = client.get("/civic/reports/export.csv")
    assert csv_res.status_code == 200
    assert "text/csv" in csv_res.content_type
    assert b"Batch Code,Created (IST),Facility,CPCB Category" in csv_res.data
    assert b"WHITE" in csv_res.data

    pdf_res = client.get("/civic/reports/export.pdf")
    assert pdf_res.status_code == 200
    assert "application/pdf" in pdf_res.content_type
    assert pdf_res.data.startswith(b"%PDF-")

    assert _login(client, facility.email, "pass123").status_code == 302
    assert client.get("/facility/reports/export.csv").status_code == 200
    assert client.get("/facility/reports/export.pdf").data.startswith(b"%PDF-")


def test_collector_accept_picked_up_and_handover_flow(client):
    facility = _create_user(
        "fac_q@mail.com",
        "pass123",
        Roles.FACILITY,
        status=ACCOUNT_STATUS[1],
        details={"facility_name": "Metro Clinic", "address": "MG Road"},
    )
    collector = _create_user(
        "col_q@mail.com",
        "pass123",
        Roles.COLLECTOR,
        status=ACCOUNT_STATUS[1],
        details={"agency_name": "GreenFleet", "collector_name": "Ravi"},
    )
    disposal = _create_user(
        "disp_q@mail.com",
        "pass123",
        Roles.DISPOSAL,
        status=ACCOUNT_STATUS[1],
        details={"unit_name": "EcoBurn CBWTF", "facility_type": "CBWTF"},
    )

    # Facility generates waste
    assert _login(client, facility.email, "pass123").status_code == 302
    fac_csrf = _extract_csrf(client.get("/facility/dashboard").data)
    gen_res = client.post(
        "/facility/api/generate_waste",
        json={"waste_item": "iv_tubes", "quantity": 5.0, "storage_location": "Bay 2"},
        headers={"X-CSRFToken": fac_csrf},
    )
    assert gen_res.status_code == 201
    wid = gen_res.get_json()["waste_id"]

    # Collector sees interactive Pending / Assigned / Picked Up options, accepts -> collects -> hands over
    assert _login(client, collector.email, "pass123").status_code == 302
    col_dash = client.get("/collector/dashboard")
    assert col_dash.status_code == 200
    assert b"markPickedUp(" in col_dash.data
    assert b"EcoBurn CBWTF" in col_dash.data
    col_csrf = _extract_csrf(col_dash.data)

    accept_res = client.post(
        f"/collector/api/accept_waste/{wid}",
        headers={"X-CSRFToken": col_csrf},
    )
    assert accept_res.status_code == 200
    assert Waste.get_by_id(wid).status == "assigned"

    pickup_res = client.post(
        f"/collector/api/collect_waste/{wid}",
        headers={"X-CSRFToken": col_csrf},
    )
    assert pickup_res.status_code == 200
    assert Waste.get_by_id(wid).status == "collected"

    handover_res = client.post(
        "/collector/api/handover",
        json={"waste_id": wid, "disposal_id": disposal.id},
        headers={"X-CSRFToken": col_csrf},
    )
    assert handover_res.status_code == 200
    assert Waste.get_by_id(wid).status == "in_transit"

    # Disposal sees incoming queue item, verifies, and marks disposed
    assert _login(client, disposal.email, "pass123").status_code == 302
    disp_dash = client.get("/disposal/dashboard")
    assert disp_dash.status_code == 200
    assert b"Incoming Waste Queue" in disp_dash.data
    assert b"Verify &amp; Dispose" in disp_dash.data
    disp_csrf = _extract_csrf(disp_dash.data)

    ver_res = client.get(f"/disposal/api/verify_waste/{wid}")
    assert ver_res.status_code == 200
    assert ver_res.get_json()["waste"]["facility"] == "Metro Clinic"

    done_res = client.post(
        f"/disposal/api/mark_disposed/{wid}",
        json={"method": "Autoclaving"},
        headers={"X-CSRFToken": disp_csrf},
    )
    assert done_res.status_code == 200
    assert Waste.get_by_id(wid).status == "disposed"
