from datetime import datetime
from zoneinfo import ZoneInfo

from flask import Response, jsonify, render_template, request
from flask_login import current_user, login_required

from app.config.constants import ACCOUNT_STATUS
from app.config.cpcb_rules import compute_48h_sla
from app.config.roles import Roles
from app.decorators import role_required
from app.models.audit_log import AuditLog
from app.models.user import User
from app.models.waste import Waste
from app.services.reports import (
    compute_waste_analytics,
    generate_csv_report,
    generate_pdf_report,
    parse_month_bounds,
)

from . import civic_bp

IST = ZoneInfo("Asia/Kolkata")


@civic_bp.route("/dashboard")
@login_required
@role_required(Roles.CIVIC)
def dashboard():
    start_of_today = datetime.now(IST).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    total_facilities = User.count(role=Roles.FACILITY)
    total_collectors = User.count(role=Roles.COLLECTOR)

    today_wastes = Waste.find(created_at_gte=start_of_today)
    waste_today_kg = sum(w.quantity for w in today_wastes)
    disposed_today_kg = sum(
        w.quantity for w in today_wastes if w.status == "disposed"
    )

    pending_users = User.find(
        roles=[Roles.FACILITY, Roles.COLLECTOR, Roles.DISPOSAL],
        status=ACCOUNT_STATUS[0],
    )
    active_collectors = User.find(
        roles=[Roles.COLLECTOR],
        status=ACCOUNT_STATUS[1],
    )

    all_wastes = Waste.find(limit=300)
    analytics = compute_waste_analytics(all_wastes)

    pickup_queue = Waste.find(statuses=["pending", "assigned", "CREATED"], limit=25)
    queue_items = [{"waste": w, "sla": compute_48h_sla(w)} for w in pickup_queue]

    total_generated = Waste.count(status="pending")
    total_assigned = Waste.count(status="assigned")
    total_collected = Waste.count(status="collected")
    total_disposed = Waste.count(status="disposed")

    audit_logs = AuditLog.recent(limit=50)

    return render_template(
        "civic/dashboard.html",
        total_facilities=total_facilities,
        total_collectors=total_collectors,
        waste_today_kg=waste_today_kg,
        disposed_today_kg=disposed_today_kg,
        pending_users=pending_users,
        active_collectors=active_collectors,
        queue_items=queue_items,
        analytics=analytics,
        total_generated=total_generated,
        total_assigned=total_assigned,
        total_collected=total_collected,
        total_disposed=total_disposed,
        audit_logs=audit_logs,
        current_month=datetime.now(IST).strftime("%Y-%m"),
    )


def _update_user_approval(uid, new_status: str, action_name: str, message: str):
    user = User.get_by_id(uid)
    if not user:
        return jsonify({"success": False, "message": "User not found"}), 404
    if user.role == Roles.CIVIC:
        return jsonify({"success": False, "message": "Cannot modify admin status"}), 400

    user.status = new_status
    user.save()

    AuditLog(
        action=action_name,
        actor_role=Roles.CIVIC,
        actor_id=current_user,
        target_type="user",
        target_id=str(user.id),
        message=f"{message}: {user.email} ({user.role})",
    ).save()

    return jsonify({"success": True, "message": message}), 200


@civic_bp.route("/api/approve_user/<uid>", methods=["POST"])
@login_required
@role_required(Roles.CIVIC)
def approve_user(uid):
    return _update_user_approval(
        uid, ACCOUNT_STATUS[1], "USER_APPROVED", "User approved"
    )


@civic_bp.route("/api/reject_user/<uid>", methods=["POST"])
@login_required
@role_required(Roles.CIVIC)
def reject_user(uid):
    return _update_user_approval(
        uid, ACCOUNT_STATUS[2], "USER_REJECTED", "User rejected"
    )


@civic_bp.route("/api/assign_waste/<wid>", methods=["POST"])
@login_required
@role_required(Roles.CIVIC)
def assign_waste(wid):
    data = request.get_json(silent=True) or {}
    collector_id = data.get("collector_id")
    if not collector_id:
        return jsonify({"success": False, "message": "Collector is required"}), 400

    collector = User.get_by_id(collector_id, role=Roles.COLLECTOR)
    if not collector or collector.status != ACCOUNT_STATUS[1]:
        return jsonify({"success": False, "message": "Active collector not found"}), 404

    waste = Waste.get_by_id(wid)
    if not waste:
        return jsonify({"success": False, "message": "Waste batch not found"}), 404

    if waste.status not in ("pending", "CREATED", "assigned"):
        return (
            jsonify(
                {
                    "success": False,
                    "message": f"Cannot assign waste in status '{waste.status}'",
                }
            ),
            409,
        )

    waste.update_fields(
        status="assigned",
        collected_by=collector.id,
        collection_requested_at=datetime.now(IST),
    )

    AuditLog(
        action="WASTE_ASSIGNED",
        actor_role=Roles.CIVIC,
        actor_id=current_user,
        target_type="waste",
        target_id=str(waste.id),
        message=f"Assigned batch {waste.batch_code or waste.id} to {collector.details.get('agency_name') or collector.email}",
    ).save()

    return (
        jsonify(
            {
                "success": True,
                "message": "Collector assigned",
                "collector": collector.details.get("agency_name") or collector.email,
            }
        ),
        200,
    )


@civic_bp.route("/reports/export.csv")
@login_required
@role_required(Roles.CIVIC)
def export_csv():
    start_dt, end_dt, month_label = parse_month_bounds(request.args.get("month"))
    wastes = Waste.find(created_at_gte=start_dt, created_at_lt=end_dt)
    csv_data = generate_csv_report(wastes)
    return Response(
        csv_data,
        mimetype="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename=medibio_compliance_{month_label}.csv"
        },
    )


@civic_bp.route("/reports/export.pdf")
@login_required
@role_required(Roles.CIVIC)
def export_pdf():
    start_dt, end_dt, month_label = parse_month_bounds(request.args.get("month"))
    wastes = Waste.find(created_at_gte=start_dt, created_at_lt=end_dt)
    pdf_bytes = generate_pdf_report(wastes, month_label, scope_title="Regional Civic Authority")
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={
            "Content-Disposition": f"attachment; filename=medibio_compliance_{month_label}.pdf"
        },
    )
