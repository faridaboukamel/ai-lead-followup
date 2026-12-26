"""Compare the app's reading of the sample leads with hand-written labels.

Run: python -m scripts.evaluate
Uses the model when ANTHROPIC_API_KEY is set (one paid call per lead), else the rules.
"""

import csv
from pathlib import Path

from app import ai, rules
from app.config import load_settings
from app.models import LeadIn

DATA = Path(__file__).parent.parent / "data"
FIELDS = ["language", "intent", "budget_aed", "urgency"]


def read(name: str) -> list[dict]:
    with open(DATA / name, encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def matches(field: str, expected: str, actual) -> bool:
    if field != "budget_aed" or not expected or actual is None:
        return expected == ("" if actual is None else str(actual))
    return abs(int(expected) - actual) <= int(expected) * 0.02  # currency rounding


def main() -> None:
    settings = load_settings()
    labels = {row["email"]: row for row in read("labels.csv")}
    correct, misses, failures = dict.fromkeys(FIELDS, 0), [], 0
    for row in read("sample_leads.csv"):
        lead = LeadIn(**row)
        if settings.mode == "ai" and not rules.is_suspicious(lead.message):
            try:
                result = ai.analyse(lead, settings)
            except ai.ModelError as error:
                failures += 1
                misses.append(f"  {lead.email}: model failed ({error}), rules used")
                result = rules.analyse(lead)
        else:
            result = rules.analyse(lead)
        for field in FIELDS:
            expected, actual = labels[lead.email][field], getattr(result, field)
            if matches(field, expected, actual):
                correct[field] += 1
            else:
                misses.append(f"  {lead.email}: {field} should be {expected or 'none'}, "
                              f"got {actual}")

    reader = settings.anthropic_model if settings.mode == "ai" else "keyword rules"
    print(f"Mode: {settings.mode} ({reader}), {len(labels)} labelled leads, "
          f"{failures} model failures")
    for field in FIELDS:
        print(f"  {field:<11}{correct[field]}/{len(labels)}")
    print("Misses:", *misses, sep="\n")


if __name__ == "__main__":
    main()
