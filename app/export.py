"""Ways out of the app: a CSV file, and an optional copy to Notion."""

import csv
import io

import httpx2

from app.config import Settings

COLUMNS = ["id", "created_at", "source", "name", "email", "phone", "company", "status", "language",
           "intent", "budget_aed", "urgency", "score", "summary", "draft"]


def to_csv(leads: list[dict]) -> str:
    def safe(value):
        # Spreadsheets run cells that start with these characters as formulas.
        if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
            return "'" + value
        return value

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(COLUMNS)
    writer.writerows([safe(lead[column]) for column in COLUMNS] for lead in leads)
    # The byte order mark makes Excel read Arabic correctly.
    return "\ufeff" + output.getvalue()


def to_notion(
    lead: dict, settings: Settings, transport: httpx2.BaseTransport | None = None
) -> None:
    """Create one page in a Notion data source. Raises httpx2.HTTPError on failure."""
    def text(value: str) -> list[dict]:
        return [{"text": {"content": value[:2000]}}]  # 2000 is Notion's limit per block

    with httpx2.Client(transport=transport, timeout=15) as client:
        client.post(
            "https://api.notion.com/v1/pages",
            headers={"Authorization": f"Bearer {settings.notion_token}",
                     "Notion-Version": "2026-03-11"},
            json={
                "parent": {"type": "data_source_id",
                           "data_source_id": settings.notion_data_source_id},
                "properties": {
                    "Name": {"title": text(lead["name"])},
                    "Email": {"email": lead["email"]},
                    "Intent": {"select": {"name": lead["intent"]}},
                    "Score": {"number": lead["score"]},
                    "Reply": {"rich_text": text(lead["draft"])},
                },
            },
        ).raise_for_status()
