"""The web app: public form, CSV import, signed webhook and review pages."""

import csv
import hashlib
import hmac
import io
import json
import logging
import secrets
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

import httpx2
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    FastAPI,
    Form,
    Header,
    HTTPException,
    Request,
    UploadFile,
)
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError

from app import export, pipeline
from app.config import Settings, load_settings
from app.db import Database
from app.models import LeadIn

HERE = Path(__file__).parent
MAX_BODY_BYTES = 1_000_000
MAX_CSV_ROWS = 500

log = logging.getLogger(__name__)
templates = Jinja2Templates(HERE / "templates")
basic_auth = HTTPBasic(auto_error=False)


def error_text(error: ValidationError) -> str:
    return "; ".join(f"{item['loc'][0]}: {item['msg']}" for item in error.errors())


def require_reviewer(
    request: Request, login: Annotated[HTTPBasicCredentials | None, Depends(basic_auth)]
) -> None:
    password = request.app.state.settings.review_password
    if not password:
        return  # local demo; the page shows a warning
    if (
        login is None
        or login.username != "reviewer"
        or not secrets.compare_digest(login.password.encode(), password.encode())
    ):
        raise HTTPException(401, "Sign in to review leads", {"WWW-Authenticate": "Basic"})


async def raw_body(request: Request) -> bytes:
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            raise HTTPException(413, "Body too large")
    return body


public = APIRouter()
review = APIRouter(dependencies=[Depends(require_reviewer)])


# --- Ways in -----------------------------------------------------------------


@public.get("/", response_class=HTMLResponse)
def enquiry_form(request: Request, lang: Literal["en", "ar"] = "en"):
    return templates.TemplateResponse(request, "form.html", {"lang": lang, "values": {}})


@public.post("/", response_class=HTMLResponse)
def submit_form(
    request: Request,
    tasks: BackgroundTasks,
    name: Annotated[str, Form()] = "",
    email: Annotated[str, Form()] = "",
    phone: Annotated[str, Form()] = "",
    company: Annotated[str, Form()] = "",
    message: Annotated[str, Form()] = "",
    lang: Literal["en", "ar"] = "en",
):
    values = {"name": name, "email": email, "phone": phone, "company": company, "message": message}
    page = {"lang": lang, "values": values}
    try:
        lead = LeadIn(**values)
    except ValidationError as error:
        page["invalid"] = {item["loc"][0] for item in error.errors()}
        return templates.TemplateResponse(request, "form.html", page, status_code=422)
    state = request.app.state
    lead_id, _ = state.db.add_lead(lead, "form")
    tasks.add_task(pipeline.process, state.db, state.settings, lead_id)
    # The same page for new and repeat senders, so it reveals nothing about who is on file.
    return templates.TemplateResponse(request, "form.html", {**page, "sent": True})


@public.post("/webhook/leads", status_code=202)
def webhook(
    request: Request,
    tasks: BackgroundTasks,
    body: Annotated[bytes, Depends(raw_body)],
    x_signature: Annotated[str, Header()] = "",
):
    """Accept one lead as JSON. X-Signature is the hex HMAC-SHA256 of the raw body."""
    state = request.app.state
    if not state.settings.webhook_secret:
        raise HTTPException(503, "Webhook is off: WEBHOOK_SECRET is not set")
    expected = hmac.new(state.settings.webhook_secret.encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected.encode(), x_signature.encode()):
        raise HTTPException(401, "Bad signature")
    try:
        lead = LeadIn(**json.loads(body))
    except ValidationError as error:
        raise HTTPException(422, error_text(error)) from error
    except (ValueError, TypeError) as error:
        raise HTTPException(400, "Body must be a JSON object") from error
    lead_id, is_new = state.db.add_lead(lead, "webhook")
    tasks.add_task(pipeline.process, state.db, state.settings, lead_id)
    return {"lead_id": lead_id, "duplicate": not is_new}


@review.post("/import", response_class=HTMLResponse)
def import_csv(request: Request, tasks: BackgroundTasks, file: UploadFile):
    content = file.file.read(MAX_BODY_BYTES + 1)
    if len(content) > MAX_BODY_BYTES:
        raise HTTPException(413, "File is larger than 1 MB")
    try:
        rows = list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"))))
    except (UnicodeDecodeError, csv.Error) as error:
        raise HTTPException(400, "The file is not a UTF-8 CSV") from error
    if len(rows) > MAX_CSV_ROWS:
        raise HTTPException(413, f"Import at most {MAX_CSV_ROWS} rows at a time")

    state = request.app.state
    result = {"added": 0, "duplicates": 0, "errors": []}
    for number, row in enumerate(rows, start=2):  # row 1 is the header
        try:
            lead = LeadIn(**{key: row.get(key) or "" for key in LeadIn.model_fields})
        except ValidationError as error:
            result["errors"].append(f"Row {number}: {error_text(error)}")
            continue
        _, is_new = state.db.add_lead(lead, "csv")
        result["added" if is_new else "duplicates"] += 1
    tasks.add_task(pipeline.process_all, state.db, state.settings)
    return queue_page(request, "pending", result)


# --- Review ------------------------------------------------------------------


def queue_page(request: Request, status: str, imported: dict | None = None):
    leads = request.app.state.db.leads()
    counts = {name: 0 for name in ("new", "pending", "approved", "rejected")}
    for lead in leads:
        counts[lead["status"]] += 1
    return templates.TemplateResponse(request, "queue.html", {
        "leads": [lead for lead in leads if lead["status"] == status],
        "status": status, "counts": counts, "imported": imported,
        "settings": request.app.state.settings,
    })


@review.get("/review", response_class=HTMLResponse)
def queue(request: Request, status: Literal["pending", "approved", "rejected"] = "pending"):
    return queue_page(request, status)


def get_lead(request: Request, lead_id: int) -> dict:
    lead = request.app.state.db.lead(lead_id)
    if lead is None or lead["status"] == "new":
        raise HTTPException(404, "No analysed lead with this number")
    return lead


@review.get("/review/{lead_id}", response_class=HTMLResponse)
def lead_page(request: Request, lead: Annotated[dict, Depends(get_lead)]):
    return templates.TemplateResponse(request, "lead.html", {
        "lead": lead, "reasons": json.loads(lead["reasons"]),
        "events": request.app.state.db.events(lead["id"]),
        "settings": request.app.state.settings,
    })


@review.post("/review/{lead_id}")
def decide(
    request: Request,
    tasks: BackgroundTasks,
    lead: Annotated[dict, Depends(get_lead)],
    action: Annotated[Literal["save", "approve", "reject"], Form()],
    draft: Annotated[str, Form(max_length=5000)] = "",
):
    # Browsers send line breaks in forms as \r\n.
    draft = draft.replace("\r\n", "\n").strip()
    if not draft:
        raise HTTPException(422, "The reply is empty")
    state = request.app.state
    if not state.db.decide(lead["id"], action, draft):
        raise HTTPException(409, "This lead has already been decided")
    if action == "approve" and state.settings.notion_token:
        tasks.add_task(copy_to_notion, state.db, state.settings, lead["id"])
    target = f"/review/{lead['id']}" if action == "save" else "/review"
    return RedirectResponse(target, status_code=303)


def copy_to_notion(db: Database, settings: Settings, lead_id: int) -> None:
    """Notion is a convenience, so a failure is noted and never undoes the approval."""
    try:
        export.to_notion(db.lead(lead_id), settings)
        db.log(lead_id, "exported", "copied to Notion")
    except httpx2.HTTPError as error:
        log.warning("Notion export failed for lead %s: %s", lead_id, type(error).__name__)
        db.log(lead_id, "export failed", type(error).__name__)


@review.get("/outbox", response_class=HTMLResponse)
def outbox(request: Request):
    return templates.TemplateResponse(request, "outbox.html", {
        "messages": request.app.state.db.outbox(), "settings": request.app.state.settings,
    })


@review.get("/export.csv")
def export_csv(request: Request):
    return Response(export.to_csv(request.app.state.db.leads()), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=leads.csv"})


# --- App ---------------------------------------------------------------------


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    db = Database(settings.database_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Pick up leads that were saved but not analysed before the last shutdown.
        threading.Thread(target=pipeline.process_all, args=(db, settings), daemon=True).start()
        yield

    app = FastAPI(title="AI lead follow-up (demo)", lifespan=lifespan)
    app.state.settings, app.state.db = settings, db

    @app.middleware("http")
    async def block_cross_site_posts(request: Request, call_next):
        """Stop another website from pressing Approve in a signed-in reviewer's browser."""
        origin = request.headers.get("sec-fetch-site", "none")
        if request.method == "POST" and origin not in ("same-origin", "none"):
            return PlainTextResponse("Cross-site request blocked", status_code=403)
        return await call_next(request)

    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    app.include_router(public)
    app.include_router(review)
    return app
