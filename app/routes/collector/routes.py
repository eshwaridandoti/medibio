from datetime import datetime
from zoneinfo import ZoneInfo

from flask import current_app, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.config.constants import ACCOUNT_STATUS
from app.config.cpcb_rules import compute_48h_sla
from app.config.roles import Roles
from app.decorators import approved_required, role_required
from app.models.audit_log import AuditLog
from app.models.user import User
from app.models.waste import Waste

from . import collector_bp

IST = ZoneInfo("Asia/Kolkata")


@collector_bp.route("/dashboard")
@login_required
@role_required(Roles.COLLECTOR)
def dashboard():
    recent_waste = Waste.find(limit=25)
    recent_items = [{"waste": w, "sla": compute_48h_sla(w)} for w in recent_waste]

    start_of_today = datetime.now(IST).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    today_waste = Waste.find(created_at_gte=start_of_today)
    pending_pickup = sum(
        1
        for w in today_waste
        if (w.status or "").lower() in ("pending", "created", "assigned")
    )
    total_collected = sum(
        1
        for w in today_waste
        if (w.status or "").lower() in ("collected", "in_transit", "disposed")
    )
    assigned_to_me = sum(
        1
        for w in recent_waste
        if (w.status or "").lower() == "assigned" and w._collected_by == current_user.id
    )

    collected_pool = Waste.find(statuses=["collected"], limit=25)
    handover_batches = [
        w
        for w in collected_pool
        if w._collected_by in (None, current_user.id)
    ]
    active_disposals = User.find(
        roles=[Roles.DISPOSAL],
        status=ACCOUNT_STATUS[1],
    )

    return render_template(
        "collector/dashboard.html",
        recent_waste=recent_waste,
        recent_items=recent_items,
        pending_pickup=pending_pickup,
        total_collected=total_collected,
        assigned_to_me=assigned_to_me,
        handover_batches=handover_batches,
        active_disposals=active_disposals,
    )


@collector_bp.route("/profile/setup", methods=["GET", "POST"])
@login_required
@role_required(Roles.COLLECTOR)
def profile_setup():
    if request.method == "POST":
        details = {
            "collector_name": request.form.get("collector_name"),
            "agency_name": request.form.get("agency_name"),
            "vehicle_number": request.form.get("vehicle_number"),
            "vehicle_type": request.form.get("vehicle_type"),
            "assigned_zone": request.form.get("assigned_zone"),
            "contact_number": request.form.get("contact_number"),
            "authorization_id": request.form.get("authorization_id"),
            "approved": current_user.status == "ACTIVE",
        }

        current_user.details = details
        current_user.save()

        return redirect(url_for("collector.dashboard"))

    return render_template("collector/profile_setup.html")


@collector_bp.route("/api/verify_facility/<fid>", methods=["GET"])
@login_required
@role_required(Roles.COLLECTOR)
@approved_required
def verify_facility(fid):
    try:
        user = User.get_by_id(fid, role=Roles.FACILITY)

        if not user:
            return jsonify({"success": False, "message": "Facility not found"}), 404

        if not user.details:
            return (
                jsonify({"success": False, "message": "Facility profile incomplete"}),
                400,
            )

        return (
            jsonify(
                {
                    "success": True,
                    "message": "Facility verified",
                    "facility": {
                        "name": user.details.get("facility_name"),
                        "type": user.details.get("facility_type"),
                    },
                }
            ),
            200,
        )

    except Exception:
        current_app.logger.exception("Facility verification failed")
        return jsonify({"success": False, "message": "Invalid Facility ID"}), 400


@collector_bp.route("/api/accept_waste/<bid>", methods=["POST"])
@login_required
@role_required(Roles.COLLECTOR)
@approved_required
def accept_waste(bid):
    try:
        waste = Waste.get_by_id(bid)

        if not waste:
            return jsonify({"success": False, "message": "Waste not found"}), 404

        if (waste.status or "").lower() not in ("pending", "created"):
            return (
                jsonify(
                    {
                        "success": False,
                        "message": f"Waste batch cannot be accepted (current status: {waste.status})",
                    }
                ),
                409,
            )

        waste.update_fields(
            status="assigned",
            collected_by=current_user.id,
            collection_requested_at=waste.collection_requested_at or datetime.now(IST),
        )

        AuditLog(
            action="WASTE_ASSIGNED",
            actor_role=Roles.COLLECTOR,
            actor_id=current_user,
            target_type="waste",
            target_id=str(waste.id),
            message=f"Collector claimed batch {waste.batch_code or waste.id}",
        ).save()

        return jsonify({"success": True, "message": "Batch assigned to you"}), 200

    except Exception:
        current_app.logger.exception("Accept waste failed")
        return jsonify({"success": False, "message": "Invalid Waste ID"}), 400


@collector_bp.route("/api/collect_waste/<bid>", methods=["POST"])
@login_required
@role_required(Roles.COLLECTOR)
@approved_required
def collect_waste(bid):
    try:
        waste = Waste.get_by_id(bid)

        if not waste:
            return jsonify({"success": False, "message": "Waste not found"}), 404

        if not waste.facility_id:
            return (
                jsonify({"success": False, "message": "Facility profile incomplete"}),
                400,
            )

        current_status = (waste.status or "").lower()
        if current_status not in ("pending", "created", "assigned"):
            return (
                jsonify(
                    {
                        "success": False,
                        "message": f"Waste batch cannot be collected (current status: {waste.status})",
                    }
                ),
                409,
            )

        if (
            current_status == "assigned"
            and waste._collected_by is not None
            and waste._collected_by != current_user.id
        ):
            return (
                jsonify(
                    {
                        "success": False,
                        "message": "This waste batch is assigned to another collector",
                    }
                ),
                403,
            )

        waste.update_fields(
            status="collected",
            collected_by=current_user.id,
            collected_at=datetime.now(IST),
        )

        AuditLog(
            action="WASTE_COLLECTED",
            actor_role=Roles.COLLECTOR,
            actor_id=current_user,
            target_type="waste",
            target_id=str(waste.id),
            message=f"Waste batch {waste.batch_code or waste.id} marked Picked Up",
        ).save()

        return jsonify({"success": True, "message": "Waste Picked Up"}), 200

    except Exception:
        current_app.logger.exception("Collect waste failed")
        return jsonify({"success": False, "message": "Invalid Waste ID"}), 400


@collector_bp.route("/api/handover", methods=["POST"])
@login_required
@role_required(Roles.COLLECTOR)
@approved_required
def handover_waste():
    data = request.get_json(silent=True) or {}
    waste_id = data.get("waste_id")
    disposal_id = data.get("disposal_id")

    if not waste_id or not disposal_id:
        return (
            jsonify(
                {
                    "success": False,
                    "message": "Select both a picked-up batch and a disposal facility",
                }
            ),
            400,
        )

    disposal_unit = User.get_by_id(disposal_id, role=Roles.DISPOSAL)
    if not disposal_unit or disposal_unit.status != ACCOUNT_STATUS[1]:
        return (
            jsonify({"success": False, "message": "Active disposal facility not found"}),
            404,
        )

    waste = Waste.get_by_id(waste_id)
    if not waste:
        return jsonify({"success": False, "message": "Waste batch not found"}), 404

    if (waste.status or "").lower() != "collected":
        return (
            jsonify(
                {
                    "success": False,
                    "message": f"Batch must be Picked Up before handover (current status: {waste.status})",
                }
            ),
            409,
        )

    if waste._collected_by is not None and waste._collected_by != current_user.id:
        return (
            jsonify(
                {
                    "success": False,
                    "message": "This waste batch belongs to another collector",
                }
            ),
            403,
        )

    unit_name = disposal_unit.details.get("unit_name") or disposal_unit.email
    waste.update_fields(
        status="in_transit",
        processing_facility=disposal_unit.id,
        transport_started_at=datetime.now(IST),
    )

    AuditLog(
        action="WASTE_HANDED_OVER",
        actor_role=Roles.COLLECTOR,
        actor_id=current_user,
        target_type="waste",
        target_id=str(waste.id),
        message=f"Batch {waste.batch_code or waste.id} handed over to {unit_name}",
    ).save()

    return (
        jsonify(
            {
                "success": True,
                "message": f"Batch handed over to {unit_name}",
            }
        ),
        200,
    )


@collector_bp.route("/api/report_issue", methods=["POST"])
@login_required
@role_required(Roles.COLLECTOR)
@approved_required
def report_issue():
    data = request.get_json(silent=True) or {}

    waste_id = data.get("waste_id")
    issue_type = (data.get("issue_type") or "").strip()
    remarks = (data.get("remarks") or "").strip()

    if not waste_id or not issue_type:
        return jsonify({"success": False, "message": "Invalid issue data"}), 400

    waste = Waste.get_by_id(waste_id)
    if not waste:
        return jsonify({"success": False, "message": "Waste not found"}), 404

    waste.update_fields(
        status="pending",
        collected_by=current_user.id,
        issue_type=issue_type,
        remarks=remarks,
    )

    AuditLog(
        action="WASTE_ISSUE_REPORTED",
        actor_role=Roles.COLLECTOR,
        actor_id=current_user,
        target_type="waste",
        target_id=str(waste.id),
        message=f"Issue reported ({issue_type}): {remarks or 'No remarks'}",
    ).save()

    return jsonify({"success": True, "message": "Issue reported successfully"}), 200
