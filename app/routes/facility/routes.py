import math
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import Response, current_app, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.config.constants import WASTE_CATEGORIES
from app.config.cpcb_rules import (
    CPCB_ITEM_MAP,
    CPCB_RULES,
    compute_48h_sla,
    resolve_cpcb_rule,
)
from app.config.roles import Roles
from app.decorators import approved_required, role_required
from app.models.audit_log import AuditLog
from app.models.waste import Waste
from app.services.reports import (
    compute_waste_analytics,
    generate_csv_report,
    generate_pdf_report,
    parse_month_bounds,
)

from . import facility_bp

IST = ZoneInfo("Asia/Kolkata")


@facility_bp.route("/dashboard")
@login_required
@role_required(Roles.FACILITY)
def dashboard():
    recent_waste = Waste.find(facility_id=current_user.id, limit=10)
    recent_items = [{"waste": w, "sla": compute_48h_sla(w)} for w in recent_waste]

    start_of_today = datetime.now(IST).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    today_waste = Waste.find(
        facility_id=current_user.id,
        created_at_gte=start_of_today,
    )
    waste_today = sum(w.quantity for w in today_waste)
    pending_pickup = sum(
        1 for w in today_waste if (w.status or "").lower() in ("pending", "assigned", "created")
    )

    all_facility_waste = Waste.find(facility_id=current_user.id, limit=200)
    analytics = compute_waste_analytics(all_facility_waste)

    return render_template(
        "facility/dashboard.html",
        recent_waste=recent_waste,
        recent_items=recent_items,
        waste_today=waste_today,
        pending_pickup=pending_pickup,
        analytics=analytics,
        cpcb_rules=CPCB_RULES,
        cpcb_item_map=CPCB_ITEM_MAP,
        current_month=datetime.now(IST).strftime("%Y-%m"),
    )


@facility_bp.route("/profile/setup", methods=["GET", "POST"])
@login_required
@role_required(Roles.FACILITY)
def profile_setup():
    if request.method == "POST":
        details = {
            "facility_name": request.form.get("facility_name"),
            "facility_type": request.form.get("facility_type"),
            "registration_id": request.form.get("registration_id"),
            "license_no": request.form.get("license_no"),
            "address": request.form.get("address"),
            "city": request.form.get("city"),
            "state": request.form.get("state"),
            "pincode": request.form.get("pincode"),
            "max_capacity": request.form.get("max_capacity"),
            "waste_categories": request.form.getlist("waste_categories"),
            "approved": current_user.status == "ACTIVE",
        }

        current_user.details = details
        current_user.save()

        return redirect(url_for("facility.dashboard"))

    return render_template("facility/profile_setup.html")


@facility_bp.route("/api/generate_waste", methods=["POST"])
@login_required
@role_required(Roles.FACILITY)
@approved_required
def generate_waste():
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"success": False, "message": "Invalid payload"}), 400

    waste_item = (data.get("waste_item") or "").strip()
    raw_category = (data.get("category") or "").strip().upper()
    storage_location = (data.get("storage_location") or "").strip()

    rule = resolve_cpcb_rule(waste_item=waste_item, category=raw_category)
    category = rule["category"] if rule else raw_category

    if category not in WASTE_CATEGORIES:
        return jsonify({"success": False, "message": "Invalid waste category"}), 400
    if not storage_location:
        return jsonify({"success": False, "message": "Storage location is required"}), 400

    try:
        quantity = float(data.get("quantity"))
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": "Quantity must be a number"}), 400

    if not math.isfinite(quantity) or quantity <= 0:
        return jsonify({"success": False, "message": "Quantity must be greater than 0"}), 400

    try:
        waste = Waste(
            category=category,
            subcategory=rule["item_label"] if rule else None,
            quantity=quantity,
            storage_location=storage_location,
            facility_id=current_user,
            status="pending",
        )
        waste.save()

        AuditLog(
            action="WASTE_GENERATED",
            actor_role=Roles.FACILITY,
            actor_id=current_user,
            target_type="waste",
            target_id=str(waste.id),
            message=f"Waste generated: {waste.category}, {waste.quantity}kg",
        ).save()

        return (
            jsonify(
                {
                    "success": True,
                    "waste_id": str(waste.id),
                    "batch_code": waste.batch_code,
                    "category": waste.category,
                    "subcategory": waste.subcategory,
                    "container": rule["container"] if rule else None,
                    "treatment": rule["treatment"] if rule else None,
                    "quantity": waste.quantity,
                    "facility": current_user.details.get("facility_name"),
                    "created_at": waste.created_at.isoformat(),
                }
            ),
            201,
        )
    except Exception:
        current_app.logger.exception("Failed to generate waste batch")
        return jsonify({"success": False, "message": "Failed to generate waste batch"}), 500


@facility_bp.route("/reports/export.csv")
@login_required
@role_required(Roles.FACILITY)
def export_csv():
    start_dt, end_dt, month_label = parse_month_bounds(request.args.get("month"))
    wastes = Waste.find(
        facility_id=current_user.id,
        created_at_gte=start_dt,
        created_at_lt=end_dt,
    )
    csv_data = generate_csv_report(wastes)
    return Response(
        csv_data,
        mimetype="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename=facility_compliance_{month_label}.csv"
        },
    )


@facility_bp.route("/reports/export.pdf")
@login_required
@role_required(Roles.FACILITY)
def export_pdf():
    start_dt, end_dt, month_label = parse_month_bounds(request.args.get("month"))
    wastes = Waste.find(
        facility_id=current_user.id,
        created_at_gte=start_dt,
        created_at_lt=end_dt,
    )
    fac_name = current_user.details.get("facility_name") or current_user.email
    pdf_bytes = generate_pdf_report(wastes, month_label, scope_title=fac_name)
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={
            "Content-Disposition": f"attachment; filename=facility_compliance_{month_label}.pdf"
        },
    )
