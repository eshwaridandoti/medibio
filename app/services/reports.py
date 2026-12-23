import csv
import io
from datetime import datetime

from fpdf import FPDF
from fpdf.enums import XPos, YPos

from app.config.cpcb_rules import IST, compute_48h_sla

CPCB_COLOR_ORDER = ["YELLOW", "RED", "WHITE", "BLUE"]


def parse_month_bounds(month_str: str | None = None):
    """Return (start_dt, end_dt, month_label) in IST for YYYY-MM (defaults to current month)."""
    now = datetime.now(IST)
    if month_str:
        try:
            year_s, mon_s = month_str.strip().split("-", 1)
            year, month = int(year_s), int(mon_s)
            if not (1 <= month <= 12):
                raise ValueError
        except ValueError:
            year, month = now.year, now.month
    else:
        year, month = now.year, now.month

    start_dt = datetime(year, month, 1, 0, 0, 0, tzinfo=IST)
    if month == 12:
        end_dt = datetime(year + 1, 1, 1, 0, 0, 0, tzinfo=IST)
    else:
        end_dt = datetime(year, month + 1, 1, 0, 0, 0, tzinfo=IST)

    return start_dt, end_dt, f"{year:04d}-{month:02d}"


def compute_waste_analytics(wastes: list) -> dict:
    """Compute CPCB category totals, status counts, and 48-hour compliance metrics."""
    category_kg = {c: 0.0 for c in CPCB_COLOR_ORDER}
    category_batches = {c: 0 for c in CPCB_COLOR_ORDER}
    other_kg = 0.0

    overdue_batches = []
    due_soon_batches = []
    compliant_count = 0

    for w in wastes:
        cat = (w.category or "").upper()
        qty = float(w.quantity or 0.0)
        if cat in category_kg:
            category_kg[cat] = round(category_kg[cat] + qty, 2)
            category_batches[cat] += 1
        else:
            other_kg = round(other_kg + qty, 2)

        sla = compute_48h_sla(w)
        if sla["is_overdue"]:
            overdue_batches.append((w, sla))
        elif sla["is_due_soon"]:
            due_soon_batches.append((w, sla))
        if not sla["is_overdue"]:
            compliant_count += 1

    total_batches = len(wastes)
    compliance_score = (
        round((compliant_count / total_batches) * 100) if total_batches > 0 else 100
    )

    return {
        "category_kg": category_kg,
        "category_batches": category_batches,
        "other_kg": other_kg,
        "total_kg": round(sum(float(w.quantity or 0.0) for w in wastes), 2),
        "total_batches": total_batches,
        "overdue_batches": overdue_batches,
        "due_soon_batches": due_soon_batches,
        "overdue_count": len(overdue_batches),
        "due_soon_count": len(due_soon_batches),
        "compliance_score": compliance_score,
    }


def _safe_text(val) -> str:
    if val is None:
        return "-"
    return str(val).encode("latin-1", "replace").decode("latin-1")


def generate_csv_report(wastes: list) -> str:
    """Serialize waste batches and 48h SLA status into CSV text."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Batch Code",
            "Created (IST)",
            "Facility",
            "CPCB Category",
            "Clinical Item",
            "Quantity (kg)",
            "Status",
            "Assigned / Collected By",
            "Disposed By",
            "Treatment / Disposal Method",
            "Age (hrs)",
            "48h SLA Status",
        ]
    )
    for w in wastes:
        sla = compute_48h_sla(w)
        created_ist = (
            w.created_at.astimezone(IST).strftime("%Y-%m-%d %H:%M")
            if w.created_at
            else ""
        )
        fac_name = (
            w.facility_id.details.get("facility_name")
            if w.facility_id and w.facility_id.details
            else "-"
        )
        col_name = (
            w.collected_by.details.get("agency_name")
            or w.collected_by.email
            if w.collected_by
            else "-"
        )
        disp_name = (
            w.disposed_by.details.get("unit_name")
            or w.disposed_by.email
            if w.disposed_by
            else "-"
        )
        writer.writerow(
            [
                w.batch_code or str(w.id),
                created_ist,
                fac_name,
                w.category,
                w.subcategory or "-",
                w.quantity,
                w.status,
                col_name,
                disp_name,
                w.disposal_method or "-",
                sla["age_hours"],
                sla["sla_state"],
            ]
        )
    return buf.getvalue()


def generate_pdf_report(wastes: list, month_label: str, scope_title: str = "Civic Authority") -> bytes:
    """Generate a monthly CPCB biomedical waste compliance PDF report."""
    analytics = compute_waste_analytics(wastes)

    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=12)
    pdf.add_page()

    # Header
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(
        0,
        10,
        _safe_text(f"MediBio - Monthly CPCB Compliance Report ({month_label})"),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(
        0,
        6,
        _safe_text(
            f"Scope: {scope_title} | Generated: {datetime.now(IST).strftime('%Y-%m-%d %H:%M IST')} | Rule: Bio-Medical Waste Management Rules, 2016"
        ),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(3)

    # Summary KPIs
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 7, "1. Summary & 48-Hour Statutory Compliance", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(
        0,
        6,
        _safe_text(
            f"Total Batches: {analytics['total_batches']}   |   "
            f"Total Weight: {analytics['total_kg']} kg   |   "
            f"48h Compliance Rate: {analytics['compliance_score']}%   |   "
            f"Overdue (>48h): {analytics['overdue_count']}"
        ),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(2)

    # CPCB 4-color breakdown
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 7, "2. CPCB Four-Color Segregation Breakdown", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "B", 9)
    for col_name, width in [("Category", 40), ("Batches", 30), ("Total Weight (kg)", 45)]:
        pdf.cell(width, 7, col_name, border=1)
    pdf.ln()

    pdf.set_font("Helvetica", "", 9)
    for cat in CPCB_COLOR_ORDER:
        pdf.cell(40, 6, cat, border=1)
        pdf.cell(30, 6, str(analytics["category_batches"][cat]), border=1)
        pdf.cell(45, 6, f"{analytics['category_kg'][cat]:.2f}", border=1)
        pdf.ln()
    pdf.ln(4)

    # Batch custody log
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 7, "3. Waste Chain-of-Custody Records", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    headers = [
        ("Batch Code", 38),
        ("Date (IST)", 32),
        ("Facility", 48),
        ("Color", 22),
        ("Qty (kg)", 20),
        ("Status", 24),
        ("Collector", 42),
        ("48h SLA", 28),
    ]
    pdf.set_font("Helvetica", "B", 8)
    for h_title, w in headers:
        pdf.cell(w, 7, h_title, border=1)
    pdf.ln()

    pdf.set_font("Helvetica", "", 8)
    if not wastes:
        pdf.cell(
            sum(w for _, w in headers),
            7,
            "No waste batches recorded for this month.",
            border=1,
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
    else:
        for w in wastes:
            sla = compute_48h_sla(w)
            created_s = (
                w.created_at.astimezone(IST).strftime("%Y-%m-%d %H:%M")
                if w.created_at
                else "-"
            )
            fac = (
                w.facility_id.details.get("facility_name")
                if w.facility_id and w.facility_id.details
                else "-"
            )
            col = (
                w.collected_by.details.get("agency_name")
                or w.collected_by.email
                if w.collected_by
                else "-"
            )
            row_vals = [
                (_safe_text(w.batch_code or w.id)[:20], 38),
                (_safe_text(created_s), 32),
                (_safe_text(fac)[:26], 48),
                (_safe_text(w.category), 22),
                (f"{float(w.quantity or 0):.1f}", 20),
                (_safe_text(w.status), 24),
                (_safe_text(col)[:22], 42),
                (_safe_text(sla["sla_state"]), 28),
            ]
            for val, width in row_vals:
                pdf.cell(width, 6, val, border=1)
            pdf.ln()

    return bytes(pdf.output())
