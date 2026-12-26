"""The steps a saved lead goes through before a person sees it."""

import logging

from app import ai, rules, scoring
from app.config import Settings
from app.db import Database
from app.models import LeadIn

log = logging.getLogger(__name__)


def process(db: Database, settings: Settings, lead_id: int) -> None:
    row = db.lead(lead_id)
    if row is None or row["status"] != "new":
        return
    lead = LeadIn(**{key: row[key] or "" for key in LeadIn.model_fields})

    suspicious = rules.is_suspicious(f"{lead.name}\n{lead.company}\n{lead.message}")
    analysis, analysed_by = None, "rules"
    if suspicious:
        # A message that gives orders to an AI never reaches the AI.
        db.log(lead_id, "flagged", "message tries to instruct an AI, so only rules were used")
    elif settings.mode == "ai":
        try:
            analysis, analysed_by = ai.analyse(lead, settings), settings.anthropic_model
        except ai.ModelError as error:
            log.warning("Lead %s: model failed (%s), using rules", lead_id, error)
            db.log(lead_id, "fallback", f"rules used because: {error}")
    analysis = analysis or rules.analyse(lead)

    score, reasons = scoring.score_lead(lead, analysis, suspicious)
    db.save_analysis(lead_id, analysis, score, reasons, analysed_by, suspicious)


def process_all(db: Database, settings: Settings) -> None:
    """Process every waiting lead, including any left over from a restart."""
    for row in db.leads("new"):
        process(db, settings, row["id"])
