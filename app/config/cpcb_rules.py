from datetime import datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
STATUTORY_LIMIT_HOURS = 48.0
DUE_SOON_THRESHOLD_HOURS = 36.0

CPCB_RULES = {
    "YELLOW": {
        "name": "Yellow (Infectious & Anatomical)",
        "badge_class": "bg-warning text-dark",
        "container": "Yellow non-chlorinated plastic bag",
        "treatment": "Incineration, plasma pyrolysis, or deep burial",
        "safety_note": "Seal at 3/4th full; never mix with sharps or recyclable plastics.",
        "items": [
            {"key": "anatomical_waste", "label": "Human / Animal Anatomical Waste"},
            {"key": "soiled_dressings", "label": "Soiled Dressings, Cotton Swabs & Bandages"},
            {"key": "expired_medicines", "label": "Expired / Discarded Medicines & Cytotoxic Drugs"},
            {"key": "lab_cultures", "label": "Microbiology & Biotechnology Lab Cultures"},
            {"key": "chemical_liquid", "label": "Chemical / Body Fluid Contaminated Linen"},
        ],
    },
    "RED": {
        "name": "Red (Contaminated Recyclable Plastics)",
        "badge_class": "bg-danger text-white",
        "container": "Red non-chlorinated plastic bag or container",
        "treatment": "Autoclaving / microwaving, shredding & authorized recycling",
        "safety_note": "Disinfect & mutilate before recycling; never incinerate chlorinated plastics.",
        "items": [
            {"key": "iv_tubes", "label": "IV Tubes, Sets & Bottles"},
            {"key": "catheters", "label": "Catheters & Drainage Tubing"},
            {"key": "gloves", "label": "Contaminated Disposable Gloves"},
            {"key": "urine_bags", "label": "Urine Bags & Dialysis Tubing"},
            {"key": "syringes_no_needle", "label": "Syringes (Without Needles) & Vacutainers"},
        ],
    },
    "WHITE": {
        "name": "White (Translucent Waste Sharps)",
        "badge_class": "bg-light text-dark border",
        "container": "Puncture-proof, leak-proof, tamper-proof translucent container",
        "treatment": "Autoclaving / dry heat sterilization followed by shredding",
        "safety_note": "Do not recap needles; fill container only up to 3/4th capacity.",
        "items": [
            {"key": "needles", "label": "Needles & Fixed-Needle Syringes"},
            {"key": "scalpels", "label": "Scalpels, Blades & Surgical Sharps"},
            {"key": "lancets", "label": "Lancets & Metal Sharps"},
        ],
    },
    "BLUE": {
        "name": "Blue (Glassware & Metallic Implants)",
        "badge_class": "bg-primary text-white",
        "container": "Puncture-proof cardboard box with blue marking",
        "treatment": "Disinfection / autoclaving followed by recycling",
        "safety_note": "Keep separate from broken infectious sharps; handle glassware with puncture-resistant gloves.",
        "items": [
            {"key": "broken_glassware", "label": "Broken or Discarded Laboratory Glassware"},
            {"key": "medicine_vials", "label": "Medicine Vials & Ampoules"},
            {"key": "metallic_implants", "label": "Metallic Body Implants & Orthopedic Hardware"},
        ],
    },
    "GENERAL": {
        "name": "General Non-Hazardous Municipal Waste",
        "badge_class": "bg-secondary text-white",
        "container": "Standard black/green municipal bin",
        "treatment": "Municipal composting / dry waste recovery",
        "safety_note": "Ensure zero biomedical contamination before municipal disposal.",
        "items": [
            {"key": "general_paper", "label": "Non-Contaminated Packaging / Office Paper"},
        ],
    },
}

CPCB_ITEM_MAP = {}
for _cat, _rule in CPCB_RULES.items():
    for _item in _rule["items"]:
        CPCB_ITEM_MAP[_item["key"]] = {
            "category": _cat,
            "item_label": _item["label"],
            "container": _rule["container"],
            "treatment": _rule["treatment"],
            "safety_note": _rule["safety_note"],
        }


def resolve_cpcb_rule(waste_item: str | None = None, category: str | None = None) -> dict | None:
    """Resolve CPCB category, container, and treatment guidance from an item key or category."""
    if waste_item:
        key = waste_item.strip().lower()
        if key in CPCB_ITEM_MAP:
            return dict(CPCB_ITEM_MAP[key])
        for entry in CPCB_ITEM_MAP.values():
            if entry["item_label"].lower() == key:
                return dict(entry)

    if category:
        cat = category.strip().upper()
        if cat in CPCB_RULES:
            rule = CPCB_RULES[cat]
            return {
                "category": cat,
                "item_label": None,
                "container": rule["container"],
                "treatment": rule["treatment"],
                "safety_note": rule["safety_note"],
            }
    return None


def compute_48h_sla(waste, now: datetime | None = None) -> dict:
    """Calculate elapsed storage hours and 48-hour statutory compliance state."""
    current = now or datetime.now(IST)
    created = waste.created_at
    if created is None:
        return {
            "age_hours": 0.0,
            "remaining_hours": STATUTORY_LIMIT_HOURS,
            "sla_state": "ON_TIME",
            "is_overdue": False,
            "is_due_soon": False,
        }
    if created.tzinfo is None:
        created = created.replace(tzinfo=IST)

    status_lower = (waste.status or "").lower()
    if status_lower in ("disposed", "verified", "cancelled"):
        end_time = waste.processed_at or waste.updated_at or current
        if end_time.tzinfo is None:
            end_time = end_time.replace(tzinfo=IST)
        age_hours = max(0.0, (end_time - created).total_seconds() / 3600.0)
        within_limit = age_hours <= STATUTORY_LIMIT_HOURS
        return {
            "age_hours": round(age_hours, 1),
            "remaining_hours": 0.0,
            "sla_state": "COMPLETED" if within_limit else "COMPLETED_LATE",
            "is_overdue": not within_limit,
            "is_due_soon": False,
        }

    age_hours = max(0.0, (current - created).total_seconds() / 3600.0)
    remaining = max(0.0, STATUTORY_LIMIT_HOURS - age_hours)
    is_overdue = age_hours >= STATUTORY_LIMIT_HOURS
    is_due_soon = not is_overdue and age_hours >= DUE_SOON_THRESHOLD_HOURS
    sla_state = "OVERDUE" if is_overdue else ("DUE_SOON" if is_due_soon else "ON_TIME")
    return {
        "age_hours": round(age_hours, 1),
        "remaining_hours": round(remaining, 1),
        "sla_state": sla_state,
        "is_overdue": is_overdue,
        "is_due_soon": is_due_soon,
    }
