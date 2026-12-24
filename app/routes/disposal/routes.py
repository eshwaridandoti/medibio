from datetime import datetime
from zoneinfo import ZoneInfo

from flask import current_app, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.config.roles import Roles
from app.decorators import approved_required, role_required
from app.models.audit_log import AuditLog
from app.models.waste import Waste

from . import disposal_bp

IST = ZoneInfo("Asia/Kolkata")


@disposal_bp.route("/dashboard")
@login_required
@role_required(Roles.DISPOSAL)
def dashboard():
    start_of_today = datetime.now(IST).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    incoming_candidates = Waste.find(statuses=["collected", "in_transit"], limit=25)
    incoming_waste = [
        w
        for w in incoming_candidates
        if w._processing_facility in (None, current_user.id)
    ]

    today_incoming = Waste.find(
        statuses=["collected", "in_transit"], created_at_gte=start_of_today
    )
    assigned_today = sum(
        1
        for w in today_incoming
        if w._processing_facility in (None, current_user.id)
    )

    disposed_waste = Waste.find(
        status="disposed",
        disposed_by=current_user.id,
        created_at_gte=start_of_today,
    )
    disposed_today_kg = sum(w.quantity for w in disposed_waste)

    return render_template(
        "disposal/dashboard.html",
        assigned_today=assigned_today,
        disposed_today_kg=disposed_today_kg,
        incoming_waste=incoming_waste,
        disposed_waste=disposed_waste,
    )


@disposal_bp.route("/profile/setup", methods=["GET", "POST"])
@login_required
@role_required(Roles.DISPOSAL)
def profile_setup():
    if request.method == "POST":
        details = {
            "unit_name": request.form.get("unit_name"),
            "facility_type": request.form.get("facility_type"),
            "license_no": request.form.get("license_no"),
            "methods": request.form.getlist("methods"),
            "capacity_per_day": request.form.get("capacity_per_day"),
            "operating_area": request.form.get("operating_area"),
            "contact_person": request.form.get("contact_person"),
            "contact_number": request.form.get("contact_number"),
            "approved": current_user.status == "ACTIVE",
        }

        current_user.details = details
        current_user.save()

        return redirect(url_for("disposal.dashboard"))

    return render_template("disposal/profile_setup.html")


@disposal_bp.route("/api/verify_waste/<wid>", methods=["GET"])
@login_required
@role_required(Roles.DISPOSAL)
@approved_required
def verify_waste(wid):
    try:
        waste = Waste.get_by_id(wid)

        if not waste or (waste.status or "").lower() not in ("collected", "in_transit"):
            return (
                jsonify({"success": False, "message": "Waste not eligible for disposal"}),
                404,
            )

        if waste._processing_facility not in (None, current_user.id):
            return (
                jsonify(
                    {
                        "success": False,
                        "message": "Waste batch is assigned to another disposal facility",
                    }
                ),
                403,
            )

        return jsonify(
            {
                "success": True,
                "waste": {
                    "id": str(waste.id),
                    "batch_code": waste.batch_code or str(waste.id),
                    "category": waste.category,
                    "quantity": waste.quantity,
                    "facility": (
                        waste.facility_id.details.get("facility_name")
                        if waste.facility_id
                        else None
                    ),
                    "agency_name": (
                        waste.collected_by.details.get("agency_name")
                        if waste.collected_by
                        else None
                    ),
                },
            }
        )

    except Exception:
        current_app.logger.exception("Disposal waste verification failed")
        return jsonify({"success": False, "message": "Invalid Waste ID"}), 400


@disposal_bp.route("/api/mark_disposed/<wid>", methods=["POST"])
@login_required
@role_required(Roles.DISPOSAL)
@approved_required
def mark_disposed(wid):
    method = ((request.get_json(silent=True) or {}).get("method") or "").strip()
    if not method:
        return jsonify({"success": False, "message": "Disposal method is required"}), 400

    waste = Waste.get_by_id(wid)
    if not waste:
        return jsonify({"success": False, "message": "Waste not found"}), 404

    if (waste.status or "").lower() not in ("collected", "in_transit"):
        return (
            jsonify(
                {
                    "success": False,
                    "message": f"Waste must be collected before disposal (current status: {waste.status})",
                }
            ),
            409,
        )

    if waste._processing_facility not in (None, current_user.id):
        return (
            jsonify(
                {
                    "success": False,
                    "message": "Waste batch is assigned to another disposal facility",
                }
            ),
            403,
        )

    waste.update_fields(
        status="disposed",
        disposed_by=current_user.id,
        processing_facility=current_user.id,
        disposal_method=method,
        disposed_quantity=waste.quantity,
        processed_at=datetime.now(IST),
    )

    AuditLog(
        action="WASTE_DISPOSED",
        actor_role=Roles.DISPOSAL,
        actor_id=current_user,
        target_type="waste",
        target_id=str(waste.id),
        message=f"Disposed using {method}",
    ).save()

    return jsonify({"success": True, "message": "Waste marked as disposed"}), 200
