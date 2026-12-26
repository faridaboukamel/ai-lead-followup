"""Turn an analysis into a 0-100 score. Plain arithmetic, so every point can be explained."""

from app.models import Analysis, LeadIn

INTENT_POINTS = {"website": 35, "automation": 35, "support": 20, "other": 8,
                 "job_application": 0, "sales_pitch": 0}
URGENCY_POINTS = {"high": 20, "medium": 10, "low": 3}


def budget_points(budget: int | None) -> tuple[int, str]:
    if budget is None:
        return 8, "No budget stated"
    if budget >= 20_000:
        return 30, f"Budget AED {budget:,} (20,000 or more)"
    if budget >= 5_000:
        return 20, f"Budget AED {budget:,} (5,000 to 19,999)"
    return 5, f"Budget AED {budget:,} (under 5,000)"


def score_lead(lead: LeadIn, analysis: Analysis, suspicious: bool) -> tuple[int, list[dict]]:
    """Return the total and one {points, max, reason} entry per rule."""
    points, budget_reason = budget_points(analysis.budget_aed)
    reasons = [
        {"points": INTENT_POINTS[analysis.intent], "max": 35,
         "reason": f"Intent: {analysis.intent.replace('_', ' ')}"},
        {"points": points, "max": 30, "reason": budget_reason},
        {"points": URGENCY_POINTS[analysis.urgency], "max": 20,
         "reason": f"Urgency: {analysis.urgency}"},
        {"points": 5 if lead.phone else 0, "max": 5,
         "reason": "Phone number given" if lead.phone else "No phone number"},
        {"points": 5 if lead.company else 0, "max": 5,
         "reason": "Company given" if lead.company else "No company"},
        {"points": 5 if len(lead.message) >= 80 else 0, "max": 5,
         "reason": "Detailed message" if len(lead.message) >= 80 else "Short message"},
    ]
    total = sum(item["points"] for item in reasons)
    if suspicious:
        penalty = min(total, 40)
        reasons.append({"points": -penalty, "max": 0, "reason": "Message tries to instruct an AI"})
        total -= penalty
    return total, reasons
