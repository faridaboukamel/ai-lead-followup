"""SQLite storage. One connection per operation keeps threads simple."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

from app.models import Analysis, LeadIn

SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY,
    created_at TEXT NOT NULL,
    source TEXT NOT NULL,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    phone TEXT UNIQUE,              -- NULL when missing, so many leads can have none
    company TEXT NOT NULL,
    message TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new'
        CHECK (status IN ('new', 'pending', 'approved', 'rejected')),
    language TEXT, intent TEXT, budget_aed INTEGER, urgency TEXT, summary TEXT,
    score INTEGER, reasons TEXT, draft TEXT,
    analysed_by TEXT,
    suspicious INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS events (  -- the history shown on each lead
    id INTEGER PRIMARY KEY,
    lead_id INTEGER NOT NULL REFERENCES leads(id),
    at TEXT NOT NULL,
    action TEXT NOT NULL,
    detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outbox (  -- mock sending: nothing leaves the machine
    id INTEGER PRIMARY KEY,
    lead_id INTEGER NOT NULL UNIQUE REFERENCES leads(id),
    at TEXT NOT NULL,
    recipient TEXT NOT NULL,
    body TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: str):
        self.path = path
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Open a connection, commit on success, roll back on error."""
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    @staticmethod
    def _log(conn: sqlite3.Connection, lead_id: int, action: str, detail: str = "") -> None:
        conn.execute(
            "INSERT INTO events (lead_id, at, action, detail) VALUES (?, ?, ?, ?)",
            (lead_id, now(), action, detail),
        )

    def log(self, lead_id: int, action: str, detail: str = "") -> None:
        with self.connect() as conn:
            self._log(conn, lead_id, action, detail)

    def add_lead(self, lead: LeadIn, source: str) -> tuple[int, bool]:
        """Save a lead. Returns (id, is_new). A repeat is noted on the original lead."""
        with self.connect() as conn:
            # OR IGNORE lets the UNIQUE columns decide, so two requests can't both win.
            cursor = conn.execute(
                "INSERT OR IGNORE INTO leads (created_at, source, name, email, phone, company,"
                " message) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (now(), source, lead.name, lead.email, lead.phone or None, lead.company,
                 lead.message),
            )
            if cursor.rowcount:
                self._log(conn, cursor.lastrowid, "received", f"via {source}")
                return cursor.lastrowid, True
            original = conn.execute(
                "SELECT id FROM leads WHERE email = ? OR phone = ? ORDER BY id LIMIT 1",
                (lead.email, lead.phone or None),
            ).fetchone()["id"]
            self._log(conn, original, "duplicate", f"via {source}: {lead.message}")
            return original, False

    def save_analysis(self, lead_id: int, analysis: Analysis, score: int, reasons: list[dict],
                      analysed_by: str, suspicious: bool) -> None:
        with self.connect() as conn:
            updated = conn.execute(
                "UPDATE leads SET status = 'pending', language = ?, intent = ?, budget_aed = ?,"
                " urgency = ?, summary = ?, draft = ?, score = ?, reasons = ?, analysed_by = ?,"
                " suspicious = ? WHERE id = ? AND status = 'new'",
                (analysis.language, analysis.intent, analysis.budget_aed, analysis.urgency,
                 analysis.summary, analysis.reply, score, json.dumps(reasons), analysed_by,
                 suspicious, lead_id),
            ).rowcount
            if updated:
                self._log(conn, lead_id, "analysed", f"by {analysed_by}, score {score}")

    def decide(self, lead_id: int, action: str, draft: str) -> bool:
        """Apply a reviewer's decision. Only works once: the lead must still be pending."""
        status = {"save": "pending", "approve": "approved", "reject": "rejected"}[action]
        with self.connect() as conn:
            before = conn.execute("SELECT draft FROM leads WHERE id = ?", (lead_id,)).fetchone()
            updated = conn.execute(
                "UPDATE leads SET status = ?, draft = ? WHERE id = ? AND status = 'pending'",
                (status, draft, lead_id),
            ).rowcount
            if not updated:
                return False
            if draft != before["draft"]:
                self._log(conn, lead_id, "edited", "draft changed by reviewer")
            if action == "approve":
                conn.execute(
                    "INSERT INTO outbox (lead_id, at, recipient, body)"
                    " SELECT id, ?, email, draft FROM leads WHERE id = ?",
                    (now(), lead_id),
                )
            if action != "save":
                self._log(conn, lead_id, status, "by reviewer")
            return True

    def lead(self, lead_id: int) -> dict | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
        return dict(row) if row else None

    def leads(self, status: str | None = None) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM leads WHERE ? IS NULL OR status = ? ORDER BY score DESC, id",
                (status, status),
            )
            return [dict(row) for row in rows]

    def events(self, lead_id: int) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM events WHERE lead_id = ? ORDER BY id", (lead_id,))
            return [dict(row) for row in rows]

    def outbox(self) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT outbox.*, leads.name, leads.language FROM outbox"
                " JOIN leads ON leads.id = lead_id ORDER BY outbox.id DESC"
            )
            return [dict(row) for row in rows]
