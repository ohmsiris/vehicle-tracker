"""
IceBox (vehicle maintenance, bills, factory purchasing) -- backend.

POST /api/extract
    multipart: `files` (the bill photos/PDFs of one bill, any number), optional
    `plate` (the vehicle the user picked, for a mismatch check).
    Reads every file with Claude IN PARALLEL and returns one draft event +
    line items + warnings. Writes NOTHING anywhere -- the review page edits
    this and a separate "confirm and save" call (not built yet) persists it.
    A file that fails to read doesn't sink the batch; it comes back with
    ok=false and an error, and a warning on the draft.

Auth: shared secret APP_TOKEN, as `X-App-Token` header or `?token=` (the owner: everything), or a person's own sign-in token
(app/users.py: the same header; only the menus the owner gave them -- role_gate).
Refuses everything if APP_TOKEN isn't configured -- each call spends real
money, so there's no open-by-default mode.
"""
import base64
import hmac
import re
from contextlib import asynccontextmanager
import json
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.concurrency import run_in_threadpool
from fastapi import BackgroundTasks, Body, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import users
from app import accounting, attendance, calendar_plan, dashboard, machine_reports, tyre_store, documents, employees, events, fleet, history, home, loans, rates, logbook, logsource, machine_mechanics, machine_plan, machinery, mgr, mgr_jobs, purchasing, repair_followup, repair_requests, service_plan, shops, stock, stock_suggest, summarize, supabase, truck_km, truck_parts, tyres
from app.purchase_extraction import read_bill as read_purchase_bill
from app.batch import build_draft
from app.categorize import MAX_ITEMS, categorize
from app.config import settings
from app.extraction import CATEGORIES, MODEL as EXTRACTION_MODEL, extract_file
from app.files import UnsupportedFile, pdf_page_images, prepare_file, split_pdf
from app.roster import load_roster, roster_prompt_text

logger = logging.getLogger("vehicle_tracker")
logging.basicConfig(level=logging.INFO)

# No public API docs: every endpoint is token-gated, but there is no reason to publish a map of them.
@asynccontextmanager
async def lifespan(_app):
    _startup_checks()
    mgr_jobs.start_scheduler()          # makes the recurring tickets (a no-op unless Supabase is configured)
    yield


app = FastAPI(title="IceBox", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1024)        # the big JSON / script answers travel 5-8x smaller (matters on a phone connection)

MAX_PARALLEL_EXTRACTIONS = 4


def _is_owner(supplied: str) -> bool:
    return bool(settings.app_token) and hmac.compare_digest((supplied or "").encode(), settings.app_token.encode())


def _check_token(header_token: str, query_token: str) -> None:
    """The owner's access code, or a person's own sign-in (which menus they may use is checked before this, in role_gate)."""
    if not settings.app_token:
        raise HTTPException(503, "APP_TOKEN is not configured on the server")
    supplied = header_token or query_token
    if _is_owner(supplied):
        return
    if supplied.startswith("u_") and users.session_user(supplied):
        return
    raise HTTPException(403, "missing or incorrect token")


def _check_owner(header_token: str, query_token: str) -> None:
    """Only the owner: the access code, or a person signed in with the owner role (the page of people and their menus)."""
    if not settings.app_token:
        raise HTTPException(503, "APP_TOKEN is not configured on the server")
    supplied = header_token or query_token
    if not (_is_owner(supplied) or (supplied.startswith("u_") and users.is_owner_user(users.session_user(supplied)))):
        raise HTTPException(403, "เฉพาะเจ้าของ")


STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.middleware("http")
async def role_gate(request, call_next):
    """A person signed in with their own name (not the owner's access code) may only reach the server paths of their menus."""
    path = request.url.path
    if path.startswith("/api/") and not path.startswith(("/api/d/", "/api/auth/")):
        supplied = request.headers.get("x-app-token") or request.query_params.get("token") or ""
        if supplied.startswith("u_") and not _is_owner(supplied):
            user = await run_in_threadpool(users.session_user, supplied)
            if user and not users.is_owner_user(user) and not users.allowed(users.clean_menus(user.get("menus")), path):
                return JSONResponse({"detail": "ไม่มีสิทธิ์ใช้เมนูนี้ — ขอเจ้าของเพิ่มเมนูให้"}, status_code=403)
    return await call_next(request)


@app.middleware("http")
async def static_cache_policy(request, call_next):
    """The page is several script/style files that must stay in step: after a
    deploy, a browser that kept an OLD board.js next to a NEW dashboard.js
    breaks the page. So the app's own files (and the page itself) are always
    re-checked with the server -- a cheap "304 not modified" when nothing
    changed -- while the fonts, which never change, are cached for a week."""
    response = await call_next(request)
    # The page is opened with ?token=... once; make sure that URL is never sent on to another site
    # (photos load from Supabase), the browser can't be talked into guessing content types, and the
    # app can't be shown inside someone else's page.
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    path = request.url.path
    if path.startswith("/static/fonts/"):
        response.headers["Cache-Control"] = "public, max-age=604800"
    elif path == "/" or path.startswith("/static/") or path.startswith("/d/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


def _startup_checks() -> None:
    """Say plainly in the log what is missing, instead of failing mysteriously on the first request."""
    missing = [name for name, val in (("APP_TOKEN", settings.app_token), ("ANTHROPIC_API_KEY", settings.anthropic_api_key),
                                      ("SUPABASE_URL", settings.supabase_url), ("SUPABASE_SERVICE_KEY", settings.supabase_service_key)) if not val]
    if missing:
        logger.error("MISSING SETTINGS: %s -- the app will start but the related features will refuse to work", ", ".join(missing))
    if os.environ.get("DEV_DASHBOARD_DEMO") or os.environ.get("DEV_FIXTURE_PATH"):
        logger.error("DEV_* variables are set: the dashboard would show MADE-UP data. Remove them from the environment.")


@app.get("/health")
def health() -> dict:
    from app import route_docx
    return {"ok": True, "pdf": bool(route_docx.soffice())}      # pdf: LibreOffice is on the server (Dockerfile)


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    # The page itself holds no data and no secrets; every API call it makes
    # is token-gated.
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> FileResponse:
    return FileResponse(STATIC_DIR / "icons" / "favicon.ico", media_type="image/x-icon")


@app.get("/api/meta")
def meta(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """What the upload page needs to build its form: the category list and
    the fleet (for the vehicle picker). Reads data/vehicle_roster.csv for
    now; becomes the vehicles table once Supabase is wired in."""
    _check_token(x_app_token, token)
    fixers = [shops.IN_HOUSE]   # in-house work is always a one-tap choice -- "ซ่อมในโรงงาน", not the mechanic's name (owner, 11 Dec 2026)
    if supabase.configured():
        try:
            fixers += [f for f in repair_requests.known_fixers() if f not in fixers]
        except supabase.SupabaseError:
            logger.exception("could not load fixer suggestions")
    roster = load_roster()
    if supabase.configured():          # km to the next oil change per truck: the bill page suggests "mileage + this" for the next time
        oil = service_plan.oil_km_by_vehicle(roster)
        roster = [{**r, "oil_km": oil.get(r.get("id"))} for r in roster]
    return {"categories": CATEGORIES, "vehicles": roster, "fixers": fixers, "shops": shops.choices(), "shop_contacts": shops.directory(),
            "usages": fleet.usage_choices(roster), "branches": fleet.BRANCHES,
            "fleet_ready": fleet.has_v6() if supabase.configured() else False,
            "fleet_v7": fleet.has_v7() if supabase.configured() else False, "vehicle_classes": fleet.VEHICLE_CLASSES,
            "fleet_v8": fleet.has_v8() if supabase.configured() else False,
            "me": users.me_for(None if _is_owner(x_app_token or token) else users.session_user(x_app_token or token))}


# --------------------------------------------------------------------------------------------- people's own sign-in (app/users.py)
def _user_call(fn, *args, **kwargs):
    if not supabase.configured():
        raise HTTPException(503, "ระบบยังไม่พร้อม")
    try:
        return fn(*args, **kwargs)
    except users.UserError as exc:
        raise HTTPException(400, str(exc))
    except supabase.SupabaseError:
        logger.exception("users")
        raise HTTPException(502, "บันทึกไม่สำเร็จ ลองใหม่อีกครั้ง")


@app.post("/api/auth/login")
def api_auth_login(body: dict = Body(...), user_agent: str = Header(default="")) -> dict:
    return _user_call(users.login, str(body.get("username") or ""), str(body.get("password") or ""), user_agent)


@app.post("/api/auth/logout")
def api_auth_logout(x_app_token: str = Header(default="")) -> dict:
    if x_app_token.startswith("u_"):
        _user_call(users.logout, x_app_token)
    return {"ok": True}


@app.get("/api/auth/invite")
def api_auth_invite(code: str = Query(default="")) -> dict:
    return _user_call(users.invite_info, code)


@app.post("/api/auth/invite")
def api_auth_accept_invite(body: dict = Body(...), user_agent: str = Header(default="")) -> dict:
    return _user_call(users.accept_invite, str(body.get("code") or ""), str(body.get("password") or ""), user_agent)


@app.get("/api/users")
def api_users(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_owner(x_app_token, token)
    return _user_call(users.list_users)


@app.post("/api/users")
def api_users_create(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_owner(x_app_token, token)
    return _user_call(users.create_user, str(body.get("name") or ""), str(body.get("username") or ""), body.get("menus") or [],
                      bool(body.get("owner")))


@app.patch("/api/users/{user_id}")
def api_users_update(user_id: int, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_owner(x_app_token, token)
    return _user_call(users.update_user, user_id, body)


@app.post("/api/users/{user_id}/invite")
def api_users_invite(user_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_owner(x_app_token, token)
    return _user_call(users.new_invite, user_id)


@app.post("/api/users/{user_id}/signout")
def api_users_signout(user_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_owner(x_app_token, token)
    return _user_call(users.sign_out_all, user_id)


# Dev-only: serves a saved extraction response so the review UI can be
# exercised without paying for a live extraction. Off unless DEV_FIXTURE_PATH
# is set; never set it in production.
_dev_fixture = os.environ.get("DEV_FIXTURE_PATH", "").strip()
if _dev_fixture:

    @app.get("/api/dev/sample-draft", include_in_schema=False)
    def dev_sample_draft() -> FileResponse:
        return FileResponse(_dev_fixture, media_type="application/json")


def _extract_one(index: int, filename: str, raw: bytes, roster_text: str) -> dict:
    result = {
        "index": index, "filename": filename, "media_type": None,
        "ok": False, "error": None, "usage": None, "extraction": None,
    }
    try:
        data, media_type = prepare_file(raw)
        result["media_type"] = media_type
        result["extraction"], result["usage"] = extract_file(data, media_type, roster_text)
        result["ok"] = True
    except UnsupportedFile as exc:
        result["error"] = str(exc)
    except Exception:
        logger.exception("extraction failed for %s", filename)
        result["error"] = "ระบบอ่านบิลไม่สำเร็จ ลองอัปโหลดใหม่อีกครั้ง"
    return result


@app.post("/api/extract")
def extract(
    files: list[UploadFile] = File(...),
    plate: str = Form(""),
    x_app_token: str = Header(default=""),
    token: str = Query(default=""),
) -> dict:
    _check_token(x_app_token, token)
    if not settings.anthropic_api_key:
        raise HTTPException(503, "ANTHROPIC_API_KEY is not configured on the server")
    if not files:
        raise HTTPException(400, "no files uploaded")
    # no cap on how many pages one bill has (owner, 25 Dec 2026: photos are never limited); they are read MAX_PARALLEL_EXTRACTIONS at a time
    raws = _read_uploads(files)

    roster = load_roster()
    roster_text = roster_prompt_text(roster)
    with ThreadPoolExecutor(max_workers=MAX_PARALLEL_EXTRACTIONS) as pool:
        results = list(pool.map(lambda a: _extract_one(a[0], a[1][0], a[1][1], roster_text), enumerate(raws)))

    return build_draft(results, roster, selected_plate=plate)


class CategorizeItem(BaseModel):
    description: str = Field(default="", max_length=500)
    unit: str | None = Field(default=None, max_length=50)


class CategorizeRequest(BaseModel):
    items: list[CategorizeItem] = Field(max_length=MAX_ITEMS)


@app.post("/api/categorize")
def categorize_lines(
    body: CategorizeRequest,
    x_app_token: str = Header(default=""),
    token: str = Query(default=""),
) -> dict:
    """Re-decides the category of bill lines from their (possibly just
    corrected) text. Text only, one cheap call -- the review page uses it so
    fixing a line's wording doesn't leave the old wording's category behind."""
    _check_token(x_app_token, token)
    if not settings.anthropic_api_key:
        raise HTTPException(503, "ANTHROPIC_API_KEY is not configured on the server")
    try:
        return {"categories": categorize([i.model_dump() for i in body.items])}
    except RuntimeError:
        logger.exception("categorize failed")
        raise HTTPException(502, "categorization failed, try again")


def _summarize_quietly(event_id: str) -> None:
    try:
        summarize.fill_summary(event_id)
    except Exception:
        logger.exception("could not write the summary for event %s", event_id)


@app.post("/api/events")
def save_event(
    background: BackgroundTasks,
    payload: str = Form(...),
    files: list[UploadFile] = File(default=[]),
    allow_duplicates: bool = Form(False),
    x_app_token: str = Header(default=""),
    token: str = Query(default=""),
):
    """
    Saves a confirmed event (a reviewed bill, or later a manual entry).
    multipart: `payload` (JSON: vehicle_id, source, event, line_items,
    attachments, bill_extractions) + `files` in the same order as
    payload.attachments. Photos go to Storage, then everything is written
    in one database call -- all or nothing. Returns {event_id, attachments}.

    409 with the earlier save's details if a bill file was already saved
    (resend with allow_duplicates=true to save it anyway).
    """
    _check_token(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    try:
        data = json.loads(payload)
        if not isinstance(data, dict):
            raise ValueError
    except ValueError:
        raise HTTPException(400, "payload is not valid JSON")
    if data.get("source") == "bill":
        data.setdefault("extraction_model", EXTRACTION_MODEL)
    # any number of files (owner, 25 Dec 2026: 20+ photos on one bill were refused as "too many files"). The page sends the bill's own
    # files here and the other photos after the first dozen a few at a time to /api/events/{id}/files, so no call grows without end.
    raws = _read_uploads(files)

    try:
        saved = events.save_event(data, raws, allow_duplicates=allow_duplicates)
        logsource.invalidate()
        # Write the one-line "what was done" AFTER replying, so saving never waits on the AI and
        # never fails because of it. (No-op until schema_v4.sql has been run.)
        if settings.anthropic_api_key:
            background.add_task(_summarize_quietly, saved["event_id"])
        return saved
    except events.InvalidEvent as exc:
        raise HTTPException(422, str(exc))
    except events.DuplicateBill as exc:
        return JSONResponse(status_code=409, content={"detail": "duplicate bill", "duplicates": exc.duplicates})
    except supabase.SupabaseError:
        logger.exception("saving event failed")
        raise HTTPException(502, "บันทึกไม่สำเร็จ ลองอีกครั้ง (ข้อมูลที่กรอกยังอยู่)")


# ------------------------------------------------------------ repair board
class NewRequest(BaseModel):
    vehicle_id: str | None = None
    problem: str = Field(default="", max_length=600)
    reported_by: str | None = Field(default=None, max_length=150)
    urgent: bool = False
    request_date: str | None = None
    shop: str | None = Field(default=None, max_length=150)             # already at a shop when it is added
    sent_date: str | None = None
    expected_return: str | None = None
    on_paper: bool | None = None                                       # False = never written on the FOH sheet (emergency)


class EditRequest(BaseModel):
    problem: str | None = Field(default=None, max_length=600)
    reported_by: str | None = Field(default=None, max_length=150)
    urgent: bool | None = None
    vehicle_id: str | None = None
    request_date: str | None = None


class RequestAction(BaseModel):
    action: str
    fixed_by: str = Field(default="", max_length=150)
    fixed_date: str | None = None
    reason: str = Field(default="", max_length=600)
    shop: str = Field(default="", max_length=150)
    sent_date: str | None = None
    expected_return: str | None = None


def _board_call(fn, *args, **kwargs):
    """Runs a repair_requests operation and maps its errors to HTTP."""
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    try:
        result = fn(*args, **kwargs)
        logsource.invalidate()          # (reads clear it too -- harmless, and a write can never be missed)
        return result
    except (repair_requests.InvalidRequest, repair_followup.InvalidFollowup) as exc:
        raise HTTPException(422, str(exc))
    except repair_requests.StaleRequest:
        raise HTTPException(409, "งานนี้ถูกเปลี่ยนสถานะไปแล้ว หน้าจอกำลังรีเฟรช")
    except supabase.SupabaseError:
        logger.exception("repair board call failed")
        raise HTTPException(502, "ทำรายการไม่สำเร็จ ลองอีกครั้ง")


@app.get("/api/requests")
def list_requests(scope: str = "active", x_app_token: str = Header(default=""), token: str = Query(default="")) -> list:
    _check_token(x_app_token, token)
    if scope not in ("active", "recent"):
        raise HTTPException(400, "scope must be active or recent")
    rows = _board_call(repair_requests.list_active if scope == "active" else repair_requests.list_recent)
    return _with_call_targets(rows) if scope == "active" else rows


def _with_call_targets(rows: list) -> list:
    """Each active request says who to ring about it (the truck's driver, or for a factory truck whoever reported it).
    Best effort: the board must still load if the driver list cannot be read."""
    if not rows or not any(isinstance(r, dict) and r.get("vehicle_id") for r in rows) or not fleet.has_v6():
        return rows
    try:
        vehicles = supabase.select_all("vehicles", {"select": "id,usage,main_driver_id", "order": "id.asc"})
        return fleet.with_call_targets(rows, vehicles, fleet.list_drivers(include_inactive=False))
    except supabase.SupabaseError:
        logger.exception("could not work out who to call")
        return rows


@app.post("/api/requests")
def create_request(body: NewRequest, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _board_call(repair_requests.create, body.model_dump())


@app.patch("/api/requests/{request_id}")
def edit_request(request_id: str, body: EditRequest, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _board_call(repair_requests.edit, request_id, body.model_dump(exclude_unset=True))


@app.post("/api/requests/{request_id}/action")
def request_action(request_id: str, body: RequestAction, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _board_call(
        repair_requests.act, request_id, body.action,
        fixed_by=body.fixed_by, fixed_date=body.fixed_date, reason=body.reason,
        shop=body.shop, sent_date=body.sent_date, expected_return=body.expected_return,
    )


@app.get("/api/requests/{request_id}/bill-choices")
def request_bill_choices(request_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The truck's saved bills, for "ผูกกับบิลที่บันทึกแล้ว"."""
    _check_token(x_app_token, token)
    return {"bills": _board_call(repair_requests.bill_choices, request_id)}


class LinkBill(BaseModel):
    event_id: str = Field(max_length=40)


@app.post("/api/requests/{request_id}/link-bill")
def request_link_bill(request_id: str, body: LinkBill, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Close a job with a bill that is already saved."""
    _check_token(x_app_token, token)
    return _board_call(repair_requests.link_bill, request_id, body.event_id)


class CheckAnswer(BaseModel):
    result: str
    note: str = Field(default="", max_length=600)


class ProgressNote(BaseModel):
    note: str = Field(default="", max_length=600)
    remind_days: int | None = None


@app.post("/api/requests/{request_id}/check")
def request_check(request_id: str, body: CheckAnswer, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The driver was asked how the car is after the shop: ok / problem (opens a new job) / skipped."""
    _check_token(x_app_token, token)
    return _board_call(repair_followup.answer_check, request_id, body.result, body.note)


@app.get("/api/requests/{request_id}/updates")
def request_updates(request_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> list:
    _check_token(x_app_token, token)
    return _board_call(repair_followup.list_updates, request_id)


@app.post("/api/requests/{request_id}/updates")
def request_add_update(request_id: str, body: ProgressNote, x_app_token: str = Header(default=""), token: str = Query(default="")) -> list:
    """A progress note on a car at a shop (optionally with a reminder on the manager's board to ask again)."""
    _check_token(x_app_token, token)
    return _board_call(repair_followup.add_update, request_id, body.note, body.remind_days)


@app.delete("/api/requests/updates/{update_id}")
def request_delete_update(update_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    _board_call(repair_followup.delete_update, update_id)
    return {"ok": True}


# --------------------------------------------------------------- dashboard
def _vehicles_with_oil_due() -> list[dict]:
    """v_vehicle_status with "ครบกำหนดที่" filled from the latest oil change + the plan's interval where the bill wrote none."""
    rows = supabase.select_all("v_vehicle_status", {"select": "*", "order": "vehicle_id.asc"})
    status = {r["vehicle_id"]: r for r in rows}
    history.fill_oil_due(status, history._oil_km(supabase.select_all("vehicles", {"select": "id,vehicle_class", "active": "eq.true", "order": "id.asc"})))
    return rows


@app.get("/api/dashboard")
def get_dashboard(
    months: int = 12,
    branch: str = "",
    x_app_token: str = Header(default=""),
    token: str = Query(default=""),
) -> dict:
    """Spend, categories, trucks, shops, fleet status and request stats for
    the dashboard page. Read-only; computed from the dashboard views (so it
    needs schema_v3_dashboard.sql applied)."""
    _check_token(x_app_token, token)
    today = repair_requests.today_bangkok()
    if os.environ.get("DEV_DASHBOARD_DEMO"):       # dev only -- made-up data, no database
        from app import dev_demo
        data = dev_demo.rows(today)
    else:
        if not supabase.configured():
            raise HTTPException(503, "Supabase is not configured on the server")
        try:
            data = {
                "events": supabase.select_all("v_events", {
                    "select": "event_id,event_date,event_month,vehicle_id,plate_number,vehicle_number,vehicle_branch,vendor,total_cost,source",
                    "order": "event_date.desc,event_id.asc"}),
                "lines": supabase.select_all("v_line_items", {
                    "select": "line_item_id,event_month,category,category_en,line_total,vehicle_branch", "order": "line_item_id.asc"}),
                "vehicles": _vehicles_with_oil_due(),
                "requests": supabase.select_all("v_requests", {
                    "select": "request_id,status,branch,days_in_status,days_to_fix,fixed_date,no_bill,has_record,status_changed_date", "order": "request_no.asc"}),
            }
        except supabase.SupabaseError:
            logger.exception("dashboard query failed")
            raise HTTPException(502, "โหลดข้อมูลภาพรวมไม่สำเร็จ ลองอีกครั้ง")
    return dashboard.build_dashboard(**data, today=today, months=months, branch=branch or None)


# ---------------------------------------------------- vehicle history (read-only)
def _history_call(fn, *args):
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    try:
        return fn(*args)
    except history.NotFound:
        raise HTTPException(404, "ไม่พบข้อมูลนี้")
    except supabase.SupabaseError:
        logger.exception("history query failed")
        raise HTTPException(502, "โหลดข้อมูลไม่สำเร็จ ลองอีกครั้ง")


@app.get("/api/vehicles")
def api_vehicles(include_inactive: bool = False, x_app_token: str = Header(default=""), token: str = Query(default="")) -> list:
    """Every active truck (or every truck ever, with include_inactive) with its status, usage, main driver
    and lifetime repair count / spend."""
    _check_token(x_app_token, token)
    return _history_call(history.list_vehicles, include_inactive)


# ------------------------------------------------------- fleet: trucks and drivers
def _fleet_call(fn, *args):
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    try:
        return fn(*args)
    except fleet.InvalidFleet as exc:
        raise HTTPException(422, str(exc))
    except fleet.NotFound:
        raise HTTPException(404, "ไม่พบข้อมูลนี้")
    except supabase.SupabaseError:
        logger.exception("fleet change failed")
        raise HTTPException(502, "ทำรายการไม่สำเร็จ ลองอีกครั้ง")


# ------------------------------------------------------------- พนักงาน (employees; salaries, loans, letters later)
# Every endpoint here needs the app token AND, when HR_PIN is set on the server, the PIN (header X-HR-Pin).
def _hr_call(pin: str, fn, *args):
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    try:
        employees.check_pin(pin)
        return fn(*args)
    except employees.PinRequired:
        raise HTTPException(423, "ส่วนพนักงานล็อกอยู่ — ใส่ PIN ก่อน")
    except employees.InvalidEmployee as exc:
        raise HTTPException(422, str(exc))
    except employees.NotFound:
        raise HTTPException(404, "ไม่พบข้อมูลนี้")
    except supabase.SupabaseError:
        logger.exception("employee change failed")
        raise HTTPException(502, "ทำรายการไม่สำเร็จ ลองอีกครั้ง")


@app.get("/api/employees/options")
def api_employee_options(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Whether the section needs a PIN, and the choices -- readable without the PIN (the page asks for it from this)."""
    _check_token(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    return employees.options()


@app.get("/api/employees/form-hints")
def api_employee_form_hints(x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    """The add / edit form's suggestions (owner, 11 Dec 2026): the shift times in use by branch and position, and the usual daily rate by
    branch, position and kind. Behind the HR PIN like the list (it holds pay)."""
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, employees.form_hints)


@app.get("/api/hr/suggestions")
def api_hr_suggestions(x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    """HR items found in the end-of-month papers, waiting for the owner to confirm."""
    from app import hr_suggest
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, hr_suggest.list_suggestions)


@app.post("/api/hr/suggestions/{sid}/apply")
def api_hr_suggestion_apply(sid: str, x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    from app import hr_suggest
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, hr_suggest.apply, sid)


@app.post("/api/hr/suggestions/{sid}/dismiss")
def api_hr_suggestion_dismiss(sid: str, x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    from app import hr_suggest
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, hr_suggest.dismiss, sid)


@app.get("/api/employees")
def api_employees(x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, employees.list_employees)


@app.get("/api/employees/{employee_id}/pay")
def api_employee_pay(employee_id: str, x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    """เงินเดือนรายเดือน: this person's pay month by month, from HQ's payroll sheets (app/payroll_people.py)."""
    from app import payroll_people
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, payroll_people.for_employee, employee_id)


@app.get("/api/employees/{employee_id}/rates")
def api_employee_rates(employee_id: str, x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, rates.list_rates, employee_id)


@app.post("/api/employees/{employee_id}/rates")
def api_add_employee_rate(employee_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, rates.add_rate, employee_id, body)


@app.delete("/api/rates/{rate_id}")
def api_delete_rate(rate_id: str, x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, rates.delete_rate, rate_id)


@app.get("/api/employees/{employee_id}/id-card")
def api_employee_id_card(employee_id: str, show: int = Query(default=0), x_app_token: str = Header(default=""), token: str = Query(default=""),
                         x_hr_pin: str = Header(default="")) -> dict:
    """เลขบัตรประชาชน on the person's page (app/staff_private.py): whether there is one; the number itself only with show=1 (แสดง)."""
    from app import staff_private
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, staff_private.view, employee_id, bool(show))


@app.put("/api/employees/{employee_id}/id-card")
def api_employee_id_card_save(employee_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""),
                              x_hr_pin: str = Header(default="")) -> dict:
    from app import staff_private
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, staff_private.save, employee_id, body)


@app.get("/api/employees/{employee_id}")
def api_employee(employee_id: str, x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, employees.get_employee, employee_id)


@app.post("/api/employees")
def api_create_employee(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, employees.create_employee, body)


@app.patch("/api/employees/{employee_id}")
def api_edit_employee(employee_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""),
                      x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, employees.edit_employee, employee_id, body)


@app.post("/api/employees/{employee_id}/role")
def api_change_role(employee_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""),
                    x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, employees.change_role, employee_id, body)


@app.delete("/api/employees/{employee_id}/role/{change_id}")
def api_delete_role_change(employee_id: str, change_id: int, x_app_token: str = Header(default=""), token: str = Query(default=""),
                           x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, employees.delete_role_change, employee_id, change_id)


@app.post("/api/employees/{employee_id}/resign")
def api_resign_employee(employee_id: str, body: dict = Body(default={}), x_app_token: str = Header(default=""), token: str = Query(default=""),
                        x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, employees.resign, employee_id, body)


@app.post("/api/employees/{employee_id}/reinstate")
def api_reinstate_employee(employee_id: str, x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, employees.reinstate, employee_id)


@app.delete("/api/employees/{employee_id}")
def api_delete_employee(employee_id: str, x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    _hr_call(x_hr_pin, employees.delete_employee, employee_id)
    return {"ok": True}


# ------------------------------------------------------------- เงินกู้ (loans): same lock as the rest of พนักงาน
@app.get("/api/loans/options")
def api_loan_options(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    return loans.options()


@app.get("/api/loans")
def api_loans(employee_id: str = "", x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, loans.list_loans, employee_id)


@app.post("/api/loans/preview")
def api_loan_preview(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, lambda: loans.preview(body, employees.today_th()))


@app.get("/api/loans/month")
def api_loan_month(month: str = "", x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, loans.month_deductions, month)


@app.post("/api/loans/month/apply")
def api_loan_month_apply(body: dict = Body(default={}), x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, loans.apply_month, body.get("month") or "", body.get("loan_ids") or None)


@app.post("/api/loans")
def api_create_loan(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, loans.create_loan, body)


@app.get("/api/loans/{loan_id}")
def api_loan(loan_id: str, x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, loans.get_loan, loan_id)


@app.patch("/api/loans/{loan_id}")
def api_edit_loan(loan_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, loans.edit_loan, loan_id, body)


@app.post("/api/loans/{loan_id}/entries")
def api_loan_entry(loan_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, loans.add_entry, loan_id, body, _who(x_app_token or token))


@app.delete("/api/loans/{loan_id}/entries/{entry_id}")
def api_loan_entry_delete(loan_id: str, entry_id: str, x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, loans.delete_entry, loan_id, entry_id, _who(x_app_token or token))


@app.post("/api/loans/{loan_id}/cancel")
def api_loan_cancel(loan_id: str, body: dict = Body(default={}), x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, loans.cancel_loan, loan_id, body, _who(x_app_token or token))


@app.delete("/api/loans/{loan_id}")
def api_loan_delete(loan_id: str, x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    _hr_call(x_hr_pin, loans.delete_loan, loan_id, _who(x_app_token or token))
    return {"ok": True}


# ------------------------------------------------------------- เวลาทำงาน (the fingerprint machine's report and the owner's decisions): same lock as พนักงาน
@app.get("/api/attendance")
def api_attendance(month: str = "", x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    """The month's shifts and flags, with each second-rate worker's วันเด็กรถ (app/attendance_truck.py): who may switch them is whoever
    may save a pay rule (the owner, _check_owner)."""
    from app import attendance_truck, mgr
    _check_token(x_app_token, token)
    try:
        _check_owner(x_app_token, token)
        owner = True
    except HTTPException:
        owner = False
    return _hr_call(x_hr_pin, attendance_truck.get_month, month, mgr.today_th(), owner)


@app.get("/api/attendance/truck/{employee_id}")
def api_attendance_truck(employee_id: str, month: str = "", x_app_token: str = Header(default=""), token: str = Query(default=""),
                         x_hr_pin: str = Header(default="")) -> dict:
    """One second-rate worker's วันเด็กรถ block, read again after a flag of his is decided (instead of the whole month): same lock as
    GET /api/attendance. app/attendance_truck.py person_block."""
    from app import attendance_truck, mgr
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, _pw_call, attendance_truck.person_block, employee_id, month, mgr.today_th())


@app.post("/api/attendance/upload")
def api_attendance_upload(file: UploadFile = File(...), x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    data = file.file.read(attendance.MAX_UPLOAD + 1)
    return _hr_call(x_hr_pin, attendance.import_report, data, file.filename or "")


@app.put("/api/attendance/review")
def api_attendance_review(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, attendance.set_review, body)


@app.get("/api/attendance/schedules")
def api_attendance_schedules(x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, attendance.list_schedules)


@app.put("/api/attendance/schedule")
def api_attendance_schedule(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, attendance.set_schedule, body)


@app.post("/api/attendance/apply-suggestions")
def api_attendance_apply(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, attendance.apply_suggestions, body.get("month") or "", str(body.get("branch") or ""))


# ------------------------------------------------------------- ใบลงเวลา (app/timeslip.py, owner 7 Dec 2026): the bookkeeper's side, same lock as เวลาทำงาน
def _ts_call(fn, *args, **kwargs):
    from app import timeslip
    try:
        return fn(*args, **kwargs)
    except timeslip.TimeslipNotReady as exc:
        raise HTTPException(503, str(exc))
    except timeslip.TimeslipError as exc:
        raise HTTPException(400, str(exc))
    except supabase.SupabaseError:
        logger.exception("timeslip")
        raise HTTPException(502, "บันทึก / โหลดไม่สำเร็จ ลองใหม่อีกครั้ง")


@app.get("/api/attendance/slips")
def api_attendance_slips(month: str = "", branch: str = "", x_app_token: str = Header(default=""), token: str = Query(default=""),
                         x_hr_pin: str = Header(default="")) -> dict:
    """The month's ใบลงเวลา of a branch (สระบุรี when none is named): its uploads and read, every slip with both reads of each cell, and
    the roll call (made on first look)."""
    from app import mgr, timeslip
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, _ts_call, timeslip.month_view, month, mgr.today_th(), branch or timeslip.BRANCH)


@app.get("/api/attendance/slips/sheet/{sheet_id}")
def api_attendance_slip_sheet(sheet_id: int, x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    """One sheet again (polled while a read runs)."""
    from app import timeslip
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, _ts_call, timeslip.sheet_view, sheet_id)


@app.post("/api/attendance/slips/{sheet_id}/scan")
def api_attendance_slip_scan(sheet_id: int, files: list[UploadFile] = File(...), replace: int = Query(default=0), hold: int = Query(default=0),
                             x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    """Photos or a scanned PDF of the slips: stored full size, read twice by Claude in the background (poll the sheet). replace = the
    slip a "ถ่ายใหม่" photo is for. Any number of files; hold=1 = a part of a big drop that is not its last: stored, read with the last."""
    from app import timeslip
    _check_token(x_app_token, token)
    uploads = _read_uploads(files)
    return _hr_call(x_hr_pin, _ts_call, timeslip.add_scan, sheet_id, uploads, _who(x_app_token or token), replace or None, True, bool(hold))


@app.post("/api/attendance/slips/{sheet_id}/reread")
def api_attendance_slip_reread(sheet_id: int, x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    """อ่านใหม่: the pages no read got through, read again in the background."""
    from app import timeslip
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, _ts_call, timeslip.reread, sheet_id, _who(x_app_token or token))


@app.get("/api/attendance/slips/{sheet_id}/scan/{n}")
def api_attendance_slip_page(sheet_id: int, n: int, x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> Response:
    from app import timeslip
    _check_token(x_app_token, token)
    data = _hr_call(x_hr_pin, _ts_call, timeslip.scan_image, sheet_id, n)
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


@app.get("/api/attendance/slips/slip/{slip_id}/image")
def api_attendance_slip_image(slip_id: int, x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> Response:
    """One slip cut out of its page, upright (ดูใบ)."""
    from app import timeslip
    _check_token(x_app_token, token)
    data = _hr_call(x_hr_pin, _ts_call, timeslip.slip_image, slip_id)
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=600"})


@app.patch("/api/attendance/slips/{slip_id}")
def api_attendance_slip_fix(slip_id: int, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""),
                            x_hr_pin: str = Header(default="")) -> dict:
    """The bookkeeper's fix of one slip: a cell, ตรงกับรูป, the person, the form, keep / drop, checked (app/timeslip.py slip_changes)."""
    from app import timeslip
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, _ts_call, timeslip.update_slip, slip_id, body, _who(x_app_token or token))


@app.post("/api/attendance/slips/{sheet_id}/checked")
def api_attendance_slips_checked(sheet_id: int, x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    """ตรวจใบลงเวลาครบ: every slip with nothing left on it is checked (only then does it reach the timetable)."""
    from app import timeslip
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, _ts_call, timeslip.mark_checked, sheet_id, _who(x_app_token or token))


# the owner's side of the slips (owner, 7 Dec 2026, "me first"): only the owner confirms what a slip suggests -- the gate of the truck-day
# switch (_check_owner) -- on top of the page's own lock; the list must still be the one he saw (409 otherwise: read again)
def _slip_owner_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except attendance.SlipsStale as exc:
        raise HTTPException(409, str(exc))


@app.post("/api/attendance/slip-items/apply")
def api_attendance_slip_apply(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    """{month, fingerprint, picks: [{key, decision} | {key, ack: true}], bulk}: the owner's choices on the slip items, written as decisions
    (ignore-duplicates: a decision made meanwhile is kept and said as skipped). app/attendance.py apply_slip_items."""
    _check_owner(x_app_token, token)
    return _hr_call(x_hr_pin, _slip_owner_call, attendance.apply_slip_items, body.get("month") or "", body.get("picks"), str(body.get("fingerprint") or ""),
                    bool(body.get("bulk")), _who(x_app_token or token))


@app.post("/api/attendance/slip-items/ack")
def api_attendance_slip_ack(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    """{month, keys, on}: ดูแล้ว on information items (on false takes it back); answers the list's new fingerprint."""
    _check_owner(x_app_token, token)
    return _hr_call(x_hr_pin, _slip_owner_call, attendance.ack_slip_items, body.get("month") or "", body.get("keys"), body.get("on", True) is not False,
                    _who(x_app_token or token))


# ------------------------------------------------------------- แบบฟอร์ม (app/forms.py, owner 7 Dec 2026): the list of the company's forms; the
# ใบลงเวลา print itself is under /api/attendance -- whoever may open เวลาทำงาน, behind the same PIN (it prints names, no pay)
def _form_call(fn, *args, **kwargs):
    from app import forms
    try:
        return fn(*args, **kwargs)
    except forms.FormError as exc:
        raise HTTPException(400, str(exc))


def _viewer_menus(supplied: str) -> list | None:
    """The menus of whoever is looking: None = the owner (every menu)."""
    if _is_owner(supplied):
        return None
    user = users.session_user(supplied) if supplied.startswith("u_") else None
    return None if users.is_owner_user(user) else users.clean_menus((user or {}).get("menus"))


@app.get("/api/forms")
def api_forms(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Every form, each with whether this person may use it (its own menu's gate) and the pay months the ใบลงเวลา prints for."""
    from app import forms
    _check_token(x_app_token, token)
    return forms.catalogue(_viewer_menus(x_app_token or token), mgr.today_th())


@app.get("/api/forms/driver-list.xlsx")
def api_form_driver_list(x_app_token: str = Header(default=""), token: str = Query(default="")) -> Response:
    """รายชื่อคนขับและรถ (app/driver_list.py, owner 22 Dec 2026): the sheets taped at the หน้าโรง window, filled from ทะเบียนรถ and
    รายชื่อพนักงาน as they are now -- names, phone numbers, plates; no pay. Whoever has the แบบฟอร์ม page."""
    from urllib.parse import quote

    from app import driver_list
    _check_token(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "ระบบยังไม่พร้อม")
    try:
        data, name = driver_list.file(mgr.today_th())
    except driver_list.ListError as exc:
        raise HTTPException(400, str(exc))
    except supabase.SupabaseError:
        logger.exception("driver list")
        raise HTTPException(502, "โหลดไม่สำเร็จ ลองใหม่อีกครั้ง")
    return Response(content=data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename=drivers.xlsx; filename*=UTF-8''{quote(name)}",
                             "Cache-Control": "private, no-store"})


@app.get("/api/forms/signin.xlsx")
def api_form_signin(group: str = "", month: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")) -> Response:
    """ใบลงชื่อ สระบุรี (app/signin_sheet.py, owner 30 Dec 2026): a pay month's sign-in sheets of the drivers or of the front of house, for
    the day the finger scanner does not work -- names and codes only; no pay. Whoever has the แบบฟอร์ม page."""
    from urllib.parse import quote

    from app import forms, signin_sheet
    _check_token(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "ระบบยังไม่พร้อม")
    try:
        data, name = signin_sheet.file(group, forms.check_month(month, mgr.today_th()))
    except (signin_sheet.SheetError, forms.FormError) as exc:
        raise HTTPException(400, str(exc))
    except supabase.SupabaseError:
        logger.exception("sign-in sheet")
        raise HTTPException(502, "โหลดไม่สำเร็จ ลองใหม่อีกครั้ง")
    return Response(content=data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename=signin.xlsx; filename*=UTF-8''{quote(name)}",
                             "Cache-Control": "private, no-store"})


@app.get("/api/attendance/forms/timeslip")
def api_form_timeslip_people(month: str = "", x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    """Who gets a ใบลงเวลา this pay month: the slips' roll-call list (codes and names only)."""
    from app import forms
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, _form_call, forms.timeslip_people, month, mgr.today_th())


@app.get("/api/attendance/forms/timeslip.html")
def api_form_timeslip(month: str = "", blank: int = 0, only: str = "", x_app_token: str = Header(default=""), token: str = Query(default=""),
                      x_hr_pin: str = Header(default="")) -> Response:
    """The ใบลงเวลา print (A4, two slips a sheet): everyone on the list, the ones in `only` (ids), or `blank` sheets with no name. Sent as a
    download (never shown as a page of this site); the forms page opens it in a window to print."""
    from urllib.parse import quote

    from app import forms
    _check_token(x_app_token, token)
    body, name = _hr_call(x_hr_pin, _form_call, forms.timeslip_form, month, mgr.today_th(), blank, only)
    return Response(content=body.encode("utf-8"), media_type="text/html; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename=timeslip.html; filename*=UTF-8''{quote(name)}",
                             "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


# ------------------------------------------------------------- เอกสารพนักงาน (หนังสือเตือน / บันทึกข้อความ): same lock as the rest of พนักงาน
@app.get("/api/documents/options")
def api_document_options(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    return documents.options()


@app.get("/api/documents")
def api_documents(employee_id: str = "", doc_type: str = "", x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, documents.list_documents, employee_id, doc_type)


@app.get("/api/documents/signature")
def api_document_signature(x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, lambda: {"data_uri": documents.get_signature()})


@app.put("/api/documents/signature")
def api_set_document_signature(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, documents.set_signature, body.get("data_uri"))


@app.delete("/api/documents/signature")
def api_clear_document_signature(x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, documents.clear_signature)


@app.get("/api/documents/suggest")
def api_document_suggest(employee_id: str, x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, documents.suggest, employee_id)


@app.post("/api/documents")
def api_create_document(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, documents.create_document, body)


@app.get("/api/documents/{doc_id}")
def api_document(doc_id: str, x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, documents.get_document, doc_id)


@app.patch("/api/documents/{doc_id}")
def api_update_document(doc_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, documents.update_document, doc_id, body)


@app.post("/api/documents/{doc_id}/print-options")
def api_document_print_options(doc_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, documents.set_print_options, doc_id, body)


@app.post("/api/documents/{doc_id}/issue")
def api_issue_document(doc_id: str, x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, documents.issue_document, doc_id)


@app.post("/api/documents/{doc_id}/kind")
def api_document_kind(doc_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    """เปลี่ยนประเภทเอกสาร of a draft (warning / memo of one employee, letter / announcement): documents.change_kind."""
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, documents.change_kind, doc_id, body)


@app.post("/api/documents/{doc_id}/acknowledge")
def api_acknowledge_document(doc_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, documents.acknowledge, doc_id, body)


@app.post("/api/documents/{doc_id}/cancel")
def api_cancel_document(doc_id: str, body: dict = Body(default={}), x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, documents.cancel_document, doc_id, body)


@app.post("/api/documents/{doc_id}/duplicate")
def api_duplicate_document(doc_id: str, x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, documents.duplicate_document, doc_id)


@app.delete("/api/documents/{doc_id}")
def api_delete_document(doc_id: str, x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    _check_token(x_app_token, token)
    _hr_call(x_hr_pin, documents.delete_document, doc_id)
    return {"ok": True}


@app.get("/api/documents/{doc_id}/file.xlsx")
def api_document_xlsx(doc_id: str, x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> Response:
    """The paper as an Excel file in the owner's memo template (app/doc_excel.py): an issued one from its frozen snapshot, a draft as it is now
    (ร่าง in the file name only). The owner's signature goes in only when the paper says ใส่ลายเซ็น, as on the printed one."""
    import base64
    from urllib.parse import quote
    from app import doc_excel
    _check_token(x_app_token, token)

    def build():
        card = documents.get_document(doc_id)
        png = None
        if card.get("with_signature"):
            uri = documents.get_signature() or ""
            if uri.startswith("data:image/png;base64,"):
                png = base64.b64decode(uri.split(",", 1)[1])
        return doc_excel.to_xlsx(card, png), doc_excel.file_name(card)

    data, name = _hr_call(x_hr_pin, build)
    return Response(content=data, media_type=XLSX, headers={"Content-Disposition": f"attachment; filename=\"document.xlsx\"; filename*=UTF-8''{quote(name)}",
                                                            "Cache-Control": "no-store"})


@app.post("/api/documents/ai-draft")
def api_document_ai_draft(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    """Claude writes เรื่อง + the body of a memo / letter / announcement from the owner's short note (app/doc_ai.py), with the kind of paper
    and the employee it should really be (the page offers to make that draft) and what it assumed. Only returned to the form: nothing is saved,
    nothing issued."""
    from app import doc_ai
    _check_token(x_app_token, token)
    return _hr_call(x_hr_pin, doc_ai.draft, body)


@app.post("/api/vehicles")
def api_create_vehicle(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _fleet_call(fleet.create_vehicle, body)


@app.patch("/api/vehicles/{vehicle_id}")
def api_edit_vehicle(vehicle_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Edits only the fields present in the body (usage, main driver, details, active = retire / bring back)."""
    _check_token(x_app_token, token)
    return _fleet_call(fleet.edit_vehicle, vehicle_id, body)


# ------------------------------------------------------------- tyres (truck page)
def _tyre_call(fn, *args, **kwargs):
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    try:
        return fn(*args, **kwargs)
    except tyres.InvalidTyre as exc:
        raise HTTPException(422, str(exc))
    except tyres.NotFound:
        raise HTTPException(404, "ไม่พบข้อมูลนี้")
    except supabase.SupabaseError:
        logger.exception("tyre call failed")
        raise HTTPException(502, "ทำรายการไม่สำเร็จ ลองอีกครั้ง")


@app.get("/api/vehicles/{vehicle_id}/tyres")
def api_vehicle_tyres(vehicle_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The truck's wheels: the tyre on each now, its age and km, the wheel's history, tyre bills not placed on a wheel yet."""
    _check_token(x_app_token, token)
    return _tyre_call(tyres.vehicle_tyres, vehicle_id)


@app.put("/api/vehicles/{vehicle_id}/tyre-spec")
def api_vehicle_tyre_spec(vehicle_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _tyre_call(tyres.save_spec, vehicle_id, body)


@app.post("/api/vehicles/{vehicle_id}/tyres")
def api_vehicle_tyre_change(vehicle_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """"บันทึกเปลี่ยนยาง": new tyres on the chosen wheels (the old ones are closed, not overwritten)."""
    _check_token(x_app_token, token)
    return _tyre_call(tyres.record_change, vehicle_id, body)


@app.post("/api/vehicles/{vehicle_id}/tyres/rotate")
def api_vehicle_tyre_rotate(vehicle_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _tyre_call(tyres.rotate, vehicle_id, body)


@app.post("/api/vehicles/{vehicle_id}/tyres/job")
def api_tyre_job(vehicle_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """"งานยาง": per wheel keep / move / new / spare; every tyre that ends up on no wheel says why and where it went."""
    _check_token(x_app_token, token)
    return _tyre_call(tyre_store.tyre_job, vehicle_id, body)


def _acc_call(fn, *args, **kwargs):
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    try:
        return fn(*args, **kwargs)
    except accounting.InvalidEntry as exc:
        raise HTTPException(422, str(exc))
    except supabase.SupabaseError:
        logger.exception("accounting call failed")
        raise HTTPException(502, "ทำรายการไม่สำเร็จ ลองอีกครั้ง")


@app.get("/api/accounts/report")
def api_accounts_report(month: str, half: str = "", branch: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """บัญชี: the checklist of what should come in and the P&L (drill-down) for a company month or one half."""
    _check_token(x_app_token, token)
    return _acc_call(accounting.report, month, int(half) if half in ("1", "2") else None, branch)


@app.post("/api/accounts/entries")
def api_accounts_add(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _acc_call(accounting.add_entry, body)


@app.delete("/api/accounts/entries/{entry_id}")
def api_accounts_delete(entry_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    _acc_call(accounting.delete_entry, entry_id)
    return {"ok": True}


@app.get("/api/accounts/docs/{doc_id}")
def api_accounts_doc(doc_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The review screen: one page of a mid / end-of-month document and the lines read from it."""
    from app import acc_docs
    _check_token(x_app_token, token)
    try:
        return _acc_call(acc_docs.doc_detail, doc_id)
    except acc_docs.BadBatch as exc:
        raise HTTPException(422, str(exc))


@app.get("/api/accounts/docs/{doc_id}/image")
def api_accounts_doc_image(doc_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> Response:
    """The scan of the page (served through the app: payroll papers are not put on a public link)."""
    from app import acc_docs
    _check_token(x_app_token, token)
    try:
        data = _acc_call(acc_docs.doc_image, doc_id)
    except acc_docs.BadBatch as exc:
        raise HTTPException(404, str(exc))
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


@app.post("/api/accounts/docs/{doc_id}/lines")
def api_accounts_doc_lines(doc_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import acc_docs
    _check_token(x_app_token, token)
    try:
        return _acc_call(acc_docs.save_lines, doc_id, list(body.get("changes") or []))
    except acc_docs.BadBatch as exc:
        raise HTTPException(422, str(exc))


@app.get("/api/electricity")
def api_electricity(branch: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """ค่าไฟฟ้า page: every PEA bill per meter (24 months), with what each month cost and why."""
    from app import electricity
    _check_token(x_app_token, token)
    return {"meters": _acc_call(electricity.summary, branch, 24)}


@app.get("/api/electricity/amr")
def api_electricity_amr(branch: str = "สระบุรี", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """ค่าไฟฟ้า › มิเตอร์ราย 15 นาที: a branch's AMR readings month by month (app/amr.py)."""
    from app import amr
    _check_token(x_app_token, token)
    return _acc_call(amr.summary, branch)


@app.get("/api/electricity/amr/day")
def api_electricity_amr_day(day: str, branch: str = "สระบุรี", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """One day, every meter of the branch, 15 minutes at a time."""
    from app import amr
    _check_token(x_app_token, token)
    try:
        return _acc_call(amr.one_day, branch, day)
    except ValueError:
        raise HTTPException(422, "วันที่ไม่ถูกต้อง")


# the morning AMR robot: the readings are fetched from PEA's site once a day (app/amr_pull.py, owner 21 Dec 2026). Owner only.
@app.get("/api/electricity/amr-pull")
def api_electricity_amr_pull(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import amr_pull
    _check_owner(x_app_token, token)
    return amr_pull.view()


@app.put("/api/electricity/amr-pull")
def api_electricity_amr_pull_set(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import amr_pull
    _check_owner(x_app_token, token)
    if not isinstance(body.get("on"), bool):
        raise HTTPException(400, "on ต้องเป็น true / false")
    try:
        return amr_pull.set_on(body["on"])
    except supabase.SupabaseError as exc:
        raise HTTPException(503, str(exc))


@app.post("/api/electricity/amr-pull/run")
def api_electricity_amr_pull_run(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import amr_pull
    _check_owner(x_app_token, token)
    if not amr_pull.ready():
        raise HTTPException(503, amr_pull.NEEDS_V131)
    if not amr_pull.logins():
        raise HTTPException(409, "ยังไม่ได้ใส่รหัส AMR ใน Railway (AMR_USER_1 / AMR_PASS_1 ...)")
    return {"started": amr_pull.start(everything=True)}


@app.get("/api/accounts/unit-cost")
def api_accounts_unit_cost(branch: str = "สระบุรี", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """งบกำไรขาดทุน › ต้นทุนต่อหน่วย: cost of one tube bag and one block, month by month (app/unit_cost.py)."""
    from app import unit_cost
    _check_token(x_app_token, token)
    return _acc_call(unit_cost.summary, branch)


@app.get("/api/accounts/year")
def api_accounts_year(branch: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """งบกำไรขาดทุน › ทั้งปี: the big P&L lines month by month (app/accounting.year)."""
    from app import accounting
    _check_token(x_app_token, token)
    return _acc_call(accounting.year, branch)


@app.get("/api/routes")
def api_routes(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """รถสาย page: each Saraburi route truck month by month -- sales, fuel, driver pay, repairs, profit (app/routes_report.py)."""
    from app import routes_report
    _check_token(x_app_token, token)
    return _acc_call(routes_report.report)


@app.post("/api/accounts/files")
def api_accounts_files_upload(files: list[UploadFile] = File(...), feed: str = Form(...), period: str = Form(...), branch: str = Form(...),
                              x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """แนบไฟล์ to a checklist row (feed) of a period: PDFs, photos, Excel. Kept; nothing is read from them here."""
    from app import acc_files
    _check_token(x_app_token, token)
    raws = _read_uploads(files)                           # any number: the page sends a big drop a few files at a time
    try:
        return {"files": _acc_call(acc_files.upload, feed, period, branch, raws)}
    except acc_files.BadFile as exc:
        raise HTTPException(422, str(exc))


@app.get("/api/accounts/files/{file_id}")
def api_accounts_file(file_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> Response:
    from urllib.parse import quote as _q
    from app import acc_files
    _check_token(x_app_token, token)
    try:
        data, mime, name = _acc_call(acc_files.download, file_id)
    except acc_files.BadFile as exc:
        raise HTTPException(404, str(exc))
    return Response(content=data, media_type=mime, headers={"Content-Disposition": f"inline; filename*=UTF-8''{_q(name)}",
                                                            "Cache-Control": "private, max-age=3600"})


@app.delete("/api/accounts/files/{file_id}")
def api_accounts_file_delete(file_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import acc_files
    _check_token(x_app_token, token)
    try:
        _acc_call(acc_files.remove, file_id)
    except acc_files.BadFile as exc:
        raise HTTPException(404, str(exc))
    return {"ok": True}


@app.post("/api/accounts/docs/{doc_id}/checked")
def api_accounts_doc_checked(doc_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """A page whose lines did not add up was looked at against the paper: mark it checked."""
    from app import acc_docs
    _check_token(x_app_token, token)
    _acc_call(acc_docs.mark_checked, doc_id)
    return {"ok": True}


@app.post("/api/accounts/route-sales")
def api_accounts_route_sales(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """ยอดขายสายรถ (โปรแกรม): re-book a month of Saraburi's route-truck sales from ยอดขายรายวัน after late corrections -- the owner only
    (app/acc_route_sales.py; the background job books the month that has just ended by itself). dry_run = only show what it would book;
    a month booked from HQ's data answers 409 until it is sent again with force."""
    from app import acc_route_sales
    _check_owner(x_app_token, token)

    def book():
        try:
            return acc_route_sales.book_month(str(body.get("branch") or acc_route_sales.BRANCH), str(body.get("month") or ""),
                                              dry_run=body.get("dry_run") is True, force=body.get("force") is True)
        except acc_route_sales.HqMonth as exc:          # before _acc_call turns every InvalidEntry into a 422
            raise HTTPException(409, str(exc))
    return _acc_call(book)


@app.post("/api/accounts/feed-mark")
def api_accounts_feed_mark(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _acc_call(accounting.mark_feed, body)


# --------------------------------------------------------------------------------------------- บัญชี › กล่องรับไฟล์ (app/inbox.py)
# Drop any monthly document; the app works out what it is, its branch and month from the content, shows a preview and books only on
# ลงบัญชี (owner, 24 Nov 2026). Mutating paths are only reachable with the ลงข้อมูล menu (users.py: the P&L menu has no /api/accounts/inbox).
def _inbox_call(fn, *args, **kwargs):
    from app import inbox
    try:
        return _acc_call(fn, *args, **kwargs)
    except inbox.NotFound as exc:
        raise HTTPException(404, str(exc))
    except inbox.Busy as exc:                     # another action on the same file is running (a second click on ลงบัญชี ...)
        raise HTTPException(409, str(exc))
    except inbox.Forbidden as exc:
        raise HTTPException(403, str(exc))
    except inbox.InboxError as exc:
        raise HTTPException(422, str(exc))


def _sees_pay(supplied: str) -> bool:
    """May this caller see per-person pay in a dropped payroll sheet? The owner, or a person with the employees (or payroll) menu."""
    if _is_owner(supplied):
        return True
    return users.sees_pay(users.session_user(supplied) if (supplied or "").startswith("u_") else None)


def _hr_access(supplied: str, pin: str) -> str:
    """บันทึกในพนักงาน on ตรวจเอกสารก่อนลงบัญชี (owner, 28 Nov 2026) writes employees, so it needs what the HR section needs today:
    the owner, or a person whose menus reach /api/hr/ (รายชื่อพนักงาน -- what /api/hr/suggestions asks), AND the HR PIN when one is
    set (employees.check_pin, as _hr_call). "ok" / "locked" (PIN not given) / "none" (a P&L-only or ลงข้อมูล-only person)."""
    supplied = supplied or ""
    if not _is_owner(supplied):
        user = users.session_user(supplied) if supplied.startswith("u_") else None
        if not user or not (users.is_owner_user(user) or users.allowed(users.clean_menus(user.get("menus")), "/api/hr/suggestions")):
            return "none"
    try:
        employees.check_pin(pin)
    except employees.PinRequired:
        return "locked"
    return "ok"


def _inbox_hr_call(supplied: str, pin: str, fn, *args):
    """An HR write from the check page: the inbox's own auth (the route checked the token; role_gate the ลงข้อมูล menu) plus the HR
    section's (_hr_access). The inbox's Thai errors map as in _inbox_call; an employee write's own refusal is a 422."""
    access = _hr_access(supplied, pin)
    if access == "none":
        raise HTTPException(403, "บันทึกเรื่องพนักงานได้เฉพาะผู้ที่มีเมนูรายชื่อพนักงาน (รวมค่าจ้าง) — ขอเจ้าของเพิ่มเมนูให้")
    if access == "locked":
        raise HTTPException(423, "ส่วนพนักงานล็อกอยู่ — ใส่ PIN ก่อน")
    try:
        return _inbox_call(fn, *args)
    except employees.InvalidEmployee as exc:
        raise HTTPException(422, str(exc))
    except employees.NotFound:
        raise HTTPException(404, "ไม่พบข้อมูลนี้")


def _read_inbox_uploads(files: list[UploadFile]) -> list[tuple]:
    """The drop box's own upload: up to inbox.MAX_FILE_BYTES (50 MB) a file. A file over it is NOT read (data None) and is refused on
    its own by inbox.upload with a Thai message; the other files of the same upload go through."""
    from app import inbox
    if len(files) > inbox.MAX_FILES:
        raise HTTPException(413, f"ส่งได้ครั้งละไม่เกิน {inbox.MAX_FILES} ไฟล์")
    out: list = []
    for f in files:
        data = f.file.read(inbox.MAX_FILE_BYTES + 1)
        out.append((f.filename or "upload", None if len(data) > inbox.MAX_FILE_BYTES else data))
    return out


@app.post("/api/accounts/inbox")
def api_inbox_upload(files: list[UploadFile] = File(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Drop files: each is stored once (same file again -> the row it already has), identified from its content and read (not booked)."""
    from app import inbox
    _check_token(x_app_token, token)
    raws = _read_inbox_uploads(files)
    return {"files": _inbox_call(inbox.upload, raws, _who(x_app_token or token))}


@app.get("/api/accounts/inbox")
def api_inbox_list(month: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The month's dropped files plus everything not booked yet (any month), newest first."""
    from app import inbox
    _check_token(x_app_token, token)
    return _inbox_call(inbox.list_files, month, _sees_pay(x_app_token or token))


@app.get("/api/accounts/inbox/{file_id}")
def api_inbox_one(file_id: str, x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    """One dropped file with its whole preview (the ดูก่อนลงบัญชี dialog; on the check page also บันทึกในพนักงาน, whose "what is there
    now" only someone with the HR section's access gets)."""
    from app import inbox
    _check_token(x_app_token, token)
    return _inbox_call(inbox.get, file_id, _sees_pay(x_app_token or token), _hr_access(x_app_token or token, x_hr_pin))


@app.get("/api/accounts/inbox/{file_id}/file")
def api_inbox_file(file_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> Response:
    """The dropped file itself (private bucket, served through the app). Only PDFs and pictures open in the browser; anything else
    (an .html dropped in the box ...) is a download, sandboxed and never sniffed -- it must never run on the app's own address, where
    the viewer's token is. PDFs get no CSP sandbox: Chrome's PDF viewer refuses to open inside one."""
    from urllib.parse import quote as _q
    from app import inbox
    _check_token(x_app_token, token)
    data, media, name, inline = _inbox_call(inbox.download, file_id, _sees_pay(x_app_token or token))
    headers = {"Content-Disposition": f"{'inline' if inline else 'attachment'}; filename*=UTF-8''{_q(name)}",
               "Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"}
    if media != "application/pdf":
        headers["Content-Security-Policy"] = "sandbox"
    return Response(content=data, media_type=media, headers=headers)


@app.get("/api/accounts/inbox/{file_id}/page/{n}")
def api_inbox_page(file_id: str, n: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> Response:
    """One page of an AI-read file as the AI saw it -- ตรวจเอกสารก่อนลงบัญชี shows it beside the lines read from it, before booking
    (owner, 28 Nov 2026). Private bucket, served through the app; a payroll file only for whoever may see pay."""
    from app import inbox
    _check_token(x_app_token, token)
    data = _inbox_call(inbox.page_image, file_id, n, _sees_pay(x_app_token or token))
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"})


@app.post("/api/accounts/inbox/{file_id}/edits")
def api_inbox_edits(file_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""),
                    x_hr_pin: str = Header(default="")) -> dict:
    """บันทึกการแก้ ({"line_edits": {"edits": {...}, "added": [...], "rows": {...}}, "version": <edits_version the page opened with>}): the
    owner's fixes to the lines before (or after) ลงบัญชี, and to the per-person tables of the advance pages ("rows": ยอดเบิก / ส่วนกลาง /
    ความผิด / อุปกรณ์, owner 29 Nov 2026); the preview is rebuilt with them, a booked file is booked again with them. A version
    that no longer matches (fixes saved from another tab meanwhile) is refused, never overwritten."""
    from app import inbox
    _check_token(x_app_token, token)
    return _inbox_call(inbox.save_edits, file_id, body.get("line_edits"), _sees_pay(x_app_token or token), str(body.get("version") or ""),
                       _hr_access(x_app_token or token, x_hr_pin))


@app.post("/api/accounts/inbox/{file_id}/points")
def api_inbox_points(file_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """จุดที่ควรตรวจ: ตรวจแล้ว ({"ids": [...], "clear": true}) or เอากลับมา (false). Only a mark with who and when; nothing booked changes."""
    from app import inbox
    _check_token(x_app_token, token)
    return _inbox_call(inbox.clear_points, file_id, body.get("ids"), body.get("clear") is not False, _who(x_app_token or token), _sees_pay(x_app_token or token))


@app.post("/api/accounts/inbox/{file_id}/slips/send")
def api_inbox_slips_send(file_id: str, body: dict = Body(default={}), x_app_token: str = Header(default=""), token: str = Query(default=""),
                         x_hr_pin: str = Header(default="")) -> dict:
    """ส่งไปหน้าใบลงเวลา ({"branch": ...} when the file does not say): the ผลิต time slips of a time sheets file handed to เวลาทำงาน ›
    ใบลงเวลา of that branch and the file's month (app/inbox_slips.py; owner, 27 Dec 2026). Answers what GET does."""
    from app import inbox_slips
    _check_token(x_app_token, token)
    supplied = x_app_token or token
    return _inbox_call(inbox_slips.send, file_id, body, _who(supplied), _sees_pay(supplied), _hr_access(supplied, x_hr_pin))


# ตรวจเอกสารก่อนลงบัญชี › บันทึกในพนักงาน (owner, 28 Nov 2026, app/inbox_hr.py): HR pages and staff loans recorded straight away, one
# item at a time, by their own buttons (never by ลงบัญชี). Each answers what GET /api/accounts/inbox/<id> does.
def _inbox_hr(file_id: str, supplied: str, pin: str, fn, *args) -> dict:
    from app import inbox
    _inbox_hr_call(supplied, pin, fn, *args)
    return _inbox_call(inbox.get, file_id, _sees_pay(supplied), _hr_access(supplied, pin))


@app.post("/api/accounts/inbox/{file_id}/hr/read")
def api_inbox_hr_read(file_id: str, x_app_token: str = Header(default=""), token: str = Query(default=""), x_hr_pin: str = Header(default="")) -> dict:
    """อ่านเรื่องพนักงาน: one text-only AI call over the file's memo pages and 1510 lines (a file read before this page; costs tokens)."""
    from app import inbox_hr
    _check_token(x_app_token, token)
    return _inbox_hr(file_id, x_app_token or token, x_hr_pin, inbox_hr.read_file, file_id)


@app.post("/api/accounts/inbox/{file_id}/hr/{item_id}/apply")
def api_inbox_hr_apply(file_id: str, item_id: str, body: dict = Body(default={}), x_app_token: str = Header(default=""), token: str = Query(default=""),
                       x_hr_pin: str = Header(default="")) -> dict:
    """บันทึก ({"fields": {...}, "employee_code": "SB-FR024"}): checked, refused when it would duplicate what is there, written in พนักงาน."""
    from app import inbox_hr
    _check_token(x_app_token, token)
    return _inbox_hr(file_id, x_app_token or token, x_hr_pin, inbox_hr.apply, file_id, item_id, body, _who(x_app_token or token))


@app.post("/api/accounts/inbox/{file_id}/hr/{item_id}/dismiss")
def api_inbox_hr_dismiss(file_id: str, item_id: str, x_app_token: str = Header(default=""), token: str = Query(default=""),
                         x_hr_pin: str = Header(default="")) -> dict:
    from app import inbox_hr
    _check_token(x_app_token, token)
    return _inbox_hr(file_id, x_app_token or token, x_hr_pin, inbox_hr.dismiss, file_id, item_id, _who(x_app_token or token))


@app.post("/api/accounts/inbox/{file_id}/hr/{item_id}/reopen")
def api_inbox_hr_reopen(file_id: str, item_id: str, x_app_token: str = Header(default=""), token: str = Query(default=""),
                        x_hr_pin: str = Header(default="")) -> dict:
    from app import inbox_hr
    _check_token(x_app_token, token)
    return _inbox_hr(file_id, x_app_token or token, x_hr_pin, inbox_hr.reopen, file_id, item_id)


@app.post("/api/accounts/inbox/{file_id}/hr/{item_id}/person")
def api_inbox_hr_person(file_id: str, item_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""),
                        x_hr_pin: str = Header(default="")) -> dict:
    """เลือกคน ({"employee_code": "SB-PD032"}): who the item is about, so the page shows that person's "what is there now"."""
    from app import inbox_hr
    _check_token(x_app_token, token)
    return _inbox_hr(file_id, x_app_token or token, x_hr_pin, inbox_hr.set_person, file_id, item_id, body.get("employee_code"))


@app.post("/api/accounts/inbox/{file_id}/category")
def api_inbox_category(file_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """เลือกหมวด ({"source_id": "cheque-2026-12-สระบุรี:r4", "account": "7200"}): the category of a cheque-run row the rules did not
    know -- remembered for the next runs, and the file is read again with it (owner, 25 Dec 2026)."""
    from app import inbox
    _check_token(x_app_token, token)
    return _inbox_call(inbox.set_category, file_id, str(body.get("source_id") or ""), str(body.get("account") or ""), _who(x_app_token or token))


@app.post("/api/accounts/inbox/{file_id}/choose")
def api_inbox_choose(file_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The owner's answer to a conflict ({"choices": {"month": "2026-11"}}): read again with it."""
    from app import inbox
    _check_token(x_app_token, token)
    return _inbox_call(inbox.choose, file_id, body.get("choices") if isinstance(body.get("choices"), dict) else {})


@app.post("/api/accounts/inbox/{file_id}/book")
def api_inbox_book(file_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import inbox
    _check_token(x_app_token, token)
    return _inbox_call(inbox.book, file_id)


@app.post("/api/accounts/inbox/suggest-account")
def api_inbox_suggest_account(body: dict = Body(default={}), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The account a line belongs to from its retyped text (check page, owner 28 Nov 2026)."""
    from app import acc_suggest
    _check_token(x_app_token, token)
    return _inbox_call(acc_suggest.suggest, str((body or {}).get("text") or ""))


@app.post("/api/accounts/inbox/{file_id}/reread")
def api_inbox_reread(file_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import inbox
    _check_token(x_app_token, token)
    return _inbox_call(inbox.reread, file_id)


@app.post("/api/accounts/inbox/{file_id}/pages/reread")
def api_inbox_pages_reread(file_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default=""),
                           x_hr_pin: str = Header(default="")) -> dict:
    """อ่านหน้านี้ใหม่ ({"pages": [9, 10]}; owner, 28 Nov 2026): only these pages read again by the AI from the images stored at the
    first read (one paid call a page) -- an advance list read before the reader took ส่วนกลาง / ความผิด / อุปกรณ์. A booked file is
    booked again. Answers what GET /api/accounts/inbox/<id> does, with "reread"."""
    from app import inbox
    _check_token(x_app_token, token)
    pages = body.get("pages") if isinstance(body, dict) else None
    if not isinstance(pages, list):
        raise HTTPException(422, "เลือกหน้าที่จะอ่านใหม่ก่อน")
    return _inbox_call(inbox.reread_pages, file_id, pages, _sees_pay(x_app_token or token), _hr_access(x_app_token or token, x_hr_pin))


@app.post("/api/accounts/inbox/{file_id}/ai")
def api_inbox_ai(file_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """อ่านด้วย AI (only on the owner's click; runs in the background, the page polls the list)."""
    from app import inbox
    _check_token(x_app_token, token)
    return _inbox_call(inbox.ai, file_id)


@app.delete("/api/accounts/inbox/{file_id}")
def api_inbox_delete(file_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """ลบ: what it booked is taken back, then the file and its row are deleted."""
    from app import inbox
    _check_token(x_app_token, token)
    res = _inbox_call(inbox.remove, file_id) or {}
    return {"ok": True, **res}


@app.get("/api/accounts/checks")
def api_accounts_checks(month: str, branch: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """ตรวจความถูกต้อง: the proofs that nothing is counted twice (app/acc_checks.py)."""
    from app import inbox
    _check_token(x_app_token, token)
    return _inbox_call(inbox.checks, month, branch)


@app.get("/api/tyre-stock")
def api_tyre_stock(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """ยางสำรอง: on hand per size, minimums, the latest moves."""
    _check_token(x_app_token, token)
    return _tyre_call(tyre_store.stock_view)


@app.post("/api/tyre-stock/moves")
def api_tyre_stock_move(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _tyre_call(tyre_store.add_moves, body)


@app.post("/api/tyre-stock/count")
def api_tyre_stock_count(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The real count per size: what differs from the ledger is corrected and returned ("หายไป 1 เส้น")."""
    _check_token(x_app_token, token)
    return _tyre_call(tyre_store.count_stock, body)


@app.post("/api/tyre-stock/redo")
def api_tyre_stock_redo(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """A rim goes to รอใส่ยางใหม่ (its tyre is finished; the shop will put a new one on)."""
    _check_token(x_app_token, token)
    return _tyre_call(tyre_store.send_redo, body)


@app.post("/api/tyre-stock/refit")
def api_tyre_stock_refit(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The new tyre is on a waiting rim (no bill to match): รอใส่ยางใหม่ -> พร้อมใช้."""
    _check_token(x_app_token, token)
    return _tyre_call(tyre_store.refit, body)


@app.post("/api/tyre-stock/bill-lines/{line_id}")
def api_tyre_stock_bill_line(line_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """A tyre-bill line into the store: new tyres on waiting rims / new wheels / not a wheel."""
    _check_token(x_app_token, token)
    return _tyre_call(tyre_store.link_bill_line, line_id, body)


@app.delete("/api/tyre-stock/bill-lines/{line_id}")
def api_tyre_stock_bill_line_undo(line_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _tyre_call(tyre_store.unlink_bill_line, line_id)


@app.post("/api/tyre-stock/min")
def api_tyre_stock_min(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _tyre_call(tyre_store.set_min, body)


@app.patch("/api/tyres/{tyre_id}")
def api_edit_tyre(tyre_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _tyre_call(tyres.edit_tyre, tyre_id, body)


@app.delete("/api/tyres/{tyre_id}")
def api_delete_tyre(tyre_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _tyre_call(tyres.delete_tyre, tyre_id)


# ------------------------------------------------------------- machinery
def _machinery_call(fn, *args, **kwargs):
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    try:
        return fn(*args, **kwargs)
    except machinery.InvalidMachinery as exc:
        raise HTTPException(422, str(exc))
    except machinery.NotFound:
        raise HTTPException(404, "ไม่พบข้อมูลนี้")
    except supabase.SupabaseError:
        logger.exception("machinery call failed")
        raise HTTPException(502, "ทำรายการไม่สำเร็จ ลองอีกครั้ง")


@app.get("/api/machinery/options")
def api_machinery_options(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return {**machinery.options(), "ready": machinery.has_v9() if supabase.configured() else False}


@app.get("/api/machines")
def api_machines(include_inactive: bool = False, x_app_token: str = Header(default=""), token: str = Query(default="")) -> list:
    _check_token(x_app_token, token)
    return _machinery_call(machinery.list_machines, include_inactive)


@app.post("/api/machines")
def api_create_machine(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _machinery_call(machinery.create_machine, body)


@app.get("/api/machines/{machine_id}")
def api_machine(machine_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _machinery_call(machinery.get_machine, machine_id)


@app.patch("/api/machines/{machine_id}")
def api_edit_machine(machine_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _machinery_call(machinery.edit_machine, machine_id, body)


@app.get("/api/machine-parts")
def api_machine_parts(q: str = "", machine_id: str = "", location: str = "", part: str = "", limit: int = 200, offset: int = 0,
                      x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _machinery_call(machinery.list_parts, q=q, machine_id=machine_id, location=location, part=part, limit=limit, offset=offset)


@app.get("/api/machine-motors")
def api_machine_motors(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _machinery_call(machinery.list_compressor_motors)


@app.post("/api/machine-parts")
def api_create_part(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _machinery_call(machinery.create_part, body)


@app.patch("/api/machine-parts/{part_id}")
def api_edit_part(part_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _machinery_call(machinery.edit_part, part_id, body)


@app.delete("/api/machine-parts/{part_id}")
def api_delete_part(part_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _machinery_call(machinery.delete_part, part_id)


@app.get("/api/machine-events")
def api_machine_events(q: str = "", machine_id: str = "", area: str = "", kind: str = "", branch: str = "", date_from: str = "", date_to: str = "",
                       limit: int = 50, offset: int = 0, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _machinery_call(machinery.list_events, q=q, machine_id=machine_id, area=area, kind=kind, branch=branch, date_from=date_from, date_to=date_to,
                           limit=limit, offset=offset)


@app.post("/api/machine-events")
def api_create_machine_event(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _machinery_call(machinery.create_event, body)


@app.patch("/api/machine-events/{event_id}")
def api_edit_machine_event(event_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _machinery_call(machinery.edit_event, event_id, body)


@app.get("/api/machinery/overview")
def api_machinery_overview(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The front page: every machine with its overdue / coming-up jobs, plus the job catalogue (intervals and levels)."""
    _check_token(x_app_token, token)
    return _machinery_call(machine_plan.overview, repair_requests.today_bangkok())


@app.get("/api/machinery/attention")
def api_machinery_attention(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The number beside the เครื่องจักร menu: how many machines have a job overdue or due within 30 days."""
    _check_token(x_app_token, token)
    return _machinery_call(machine_plan.attention_now, repair_requests.today_bangkok())


@app.get("/api/machines/{machine_id}/plan")
def api_machine_plan(machine_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _machinery_call(machine_plan.machine_plan, machine_id, repair_requests.today_bangkok())


@app.put("/api/machines/{machine_id}/overhaul-round")
def api_set_overhaul_round(machine_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """"โอเวอร์ฮอลในอีก N รอบถ่ายน้ำมัน" on a machine whose last overhaul has no date."""
    _check_token(x_app_token, token)
    return _machinery_call(machine_plan.set_overhaul_round, machine_id, body, repair_requests.today_bangkok())


@app.post("/api/machines/{machine_id}/readings")
def api_add_machine_reading(machine_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _machinery_call(machine_plan.add_reading, machine_id, body)


@app.delete("/api/machine-readings/{reading_id}")
def api_delete_machine_reading(reading_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _machinery_call(machine_plan.delete_reading, reading_id)


@app.get("/api/machine-mechanics")
def api_machine_mechanics(include_inactive: bool = False, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The mechanics who work on the machines (not the truck mechanics)."""
    _check_token(x_app_token, token)
    return _machinery_call(machine_mechanics.list_mechanics, include_inactive)


@app.post("/api/machine-mechanics")
def api_add_machine_mechanic(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _machinery_call(machine_mechanics.create_mechanic, body)


@app.patch("/api/machine-mechanics/{mechanic_id}")
def api_edit_machine_mechanic(mechanic_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _machinery_call(machine_mechanics.edit_mechanic, mechanic_id, body)


@app.delete("/api/machine-mechanics/{mechanic_id}")
def api_delete_machine_mechanic(mechanic_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _machinery_call(machine_mechanics.delete_mechanic, mechanic_id)


@app.post("/api/machines/{machine_id}/jobs-done")
def api_machine_jobs_done(machine_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """"บันทึกว่าทำแล้ว" for one or more planned jobs of a machine (one maintenance report each)."""
    _check_token(x_app_token, token)
    return _machinery_call(machine_plan.jobs_done, machine_id, body)


@app.get("/api/machines/{machine_id}/visits/{day}")
def api_machine_visit(machine_id: str, day: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """One service visit: the planned jobs done on this machine that day, as one event."""
    _check_token(x_app_token, token)
    return _machinery_call(machine_plan.get_visit, machine_id, day)


@app.put("/api/machines/{machine_id}/visits/{day}")
def api_save_machine_visit(machine_id: str, day: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Edit a visit as one event: its date, hour-meter figure, who, cost, notes and which jobs were done."""
    _check_token(x_app_token, token)
    return _machinery_call(machine_plan.save_visit, machine_id, day, body)


@app.get("/api/machine-programs")
def api_machine_programs(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _machinery_call(machine_plan.programs_view)


@app.post("/api/machine-programs")
def api_add_machine_program(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _machinery_call(machine_plan.add_program, body)


@app.put("/api/machine-programs/{code}")
def api_save_machine_program(code: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _machinery_call(machine_plan.save_program, code, body)


@app.delete("/api/machine-programs/{code}")
def api_delete_machine_program(code: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _machinery_call(machine_plan.delete_program, code)


@app.put("/api/machine-program-assignments")
def api_assign_machine_programs(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Which machine follows which program: {changes: [{machine_id, program_code}]}."""
    _check_token(x_app_token, token)
    return _machinery_call(machine_plan.assign_programs, body)


# ------------------------------------------------------------- maintenance program
def _plan_call(fn, *args, **kwargs):
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    try:
        return fn(*args, **kwargs)
    except service_plan.InvalidPlan as exc:
        raise HTTPException(422, str(exc))
    except service_plan.NotFound:
        raise HTTPException(404, "ไม่พบข้อมูลนี้")
    except supabase.SupabaseError:
        logger.exception("maintenance plan call failed")
        raise HTTPException(502, "ทำรายการไม่สำเร็จ ลองอีกครั้ง")


@app.put("/api/plan/vehicles/{vehicle_id}/odometer-broken")
def api_plan_odometer_broken(vehicle_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """"ไมล์เสีย": this truck's plan goes by its group's months instead of km."""
    _check_token(x_app_token, token)
    return _plan_call(service_plan.set_odometer_broken, vehicle_id, body.get("broken"))


@app.post("/api/plan/services")
def api_plan_record_service(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _plan_call(service_plan.record_service, body)


# ------------------------------------------------------------- buying for the factory: purchase bills, prices, stock
def _buy_call(fn, *args, **kwargs):
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    try:
        return fn(*args, **kwargs)
    except (purchasing.InvalidPurchase, stock.InvalidStock, shops.InvalidShop, truck_parts.InvalidPart) as exc:
        raise HTTPException(422, str(exc))
    except (purchasing.NotFound, stock.NotFound, truck_parts.NotFound):
        raise HTTPException(404, "ไม่พบรายการนี้")
    except supabase.SupabaseError:
        logger.exception("purchasing call failed")
        raise HTTPException(502, "ทำรายการไม่สำเร็จ ลองอีกครั้ง")


def _read_uploads(files: list[UploadFile], limit: int | None = None) -> list[tuple[str, bytes]]:
    """The uploaded files as (name, bytes). limit = the most files one call may carry; None = any number (each file is still size-capped)."""
    if limit is not None and len(files) > limit:
        raise HTTPException(413, f"too many files (max {limit})")
    out = []
    for f in files:
        data = f.file.read(settings.max_file_bytes + 1)
        if len(data) > settings.max_file_bytes:
            raise HTTPException(413, f"{f.filename} is larger than {settings.max_file_bytes // (1024 * 1024)} MB")
        out.append((f.filename or "upload", data))
    return out


@app.post("/api/pdf/pages")
def api_pdf_pages(file: UploadFile = File(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """A picked PDF -> its pages as single-page PDFs (base64), so the bill pages can offer "each page is a separate bill" (owner, 16 Dec 2026).
    Nothing is saved or read by AI here. A one-page PDF -> pages: 1 and no files."""
    _check_token(x_app_token, token)
    (name, raw), = _read_uploads([file], 1)
    try:
        pages = split_pdf(raw)
    except UnsupportedFile as exc:
        raise HTTPException(422, f"{name}: {exc}")
    return {"pages": len(pages), "files": [base64.standard_b64encode(p).decode("ascii") for p in pages] if len(pages) > 1 else []}


@app.post("/api/pdf/preview")
def api_pdf_preview(file: UploadFile = File(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """A bill PDF -> its pages as JPEGs (base64), shown in บิลต้นฉบับ like photos (owner, 16 Dec 2026). Nothing is saved or read by AI."""
    _check_token(x_app_token, token)
    (name, raw), = _read_uploads([file], 1)
    try:
        pages = pdf_page_images(raw)
    except UnsupportedFile as exc:
        raise HTTPException(422, f"{name}: {exc}")
    return {"pages": [base64.standard_b64encode(p).decode("ascii") for p in pages]}


@app.get("/api/purchases/options")
def api_purchase_options(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _buy_call(purchasing.options)


@app.post("/api/purchases/extract")
def api_purchase_extract(files: list[UploadFile] = File(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The photos / PDF pages of ONE purchase bill, any number of them -> a draft for the review page (nothing is saved)."""
    _check_token(x_app_token, token)
    if not settings.anthropic_api_key:
        raise HTTPException(503, "ANTHROPIC_API_KEY is not configured on the server")
    raws = _read_uploads(files)
    if not raws:
        raise HTTPException(400, "no files uploaded")
    prepared = []
    for name, raw in raws:
        try:
            prepared.append(prepare_file(raw))
        except UnsupportedFile as exc:
            raise HTTPException(422, f"{name}: {exc}")
    try:
        extraction, usage = read_purchase_bill(prepared)
    except Exception:
        logger.exception("purchase extraction failed")
        raise HTTPException(502, "ระบบอ่านบิลไม่สำเร็จ ลองอัปโหลดใหม่อีกครั้ง")
    items = _buy_call(purchasing.items_with_aliases) if purchasing.has_v16() else []
    return {"draft": purchasing.draft_from_extraction(extraction, items), "extraction": extraction, "usage": usage}


@app.post("/api/purchases")
def api_purchase_save(payload: str = Form(...), files: list[UploadFile] = File(default=[]), allow_duplicates: bool = Form(False),
                      x_app_token: str = Header(default=""), token: str = Query(default="")):
    _check_token(x_app_token, token)
    try:
        data = json.loads(payload)
        if not isinstance(data, dict):
            raise ValueError
    except ValueError:
        raise HTTPException(400, "payload is not valid JSON")
    raws = _read_uploads(files)                           # any number of pages (owner, 25 Dec 2026: photos are never limited)
    try:
        out = _buy_call(purchasing.save_bill, data, raws, allow_duplicates=allow_duplicates, extraction_model=EXTRACTION_MODEL)
        stock_suggest.suggest_soon()                          # รอจับคู่'s suggestions are ready by the time the page is opened
        return out
    except purchasing.DuplicateBill as exc:
        return JSONResponse(status_code=409, content={"detail": exc.message, "duplicates": exc.found})


@app.get("/api/purchases")
def api_purchases(limit: int = Query(default=100), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _buy_call(purchasing.list_bills, limit)


@app.get("/api/machines/{machine_id}/prices")
def api_machine_prices(machine_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Every price and part known for one machine (its repair bills, lines marked for it, its model's reference parts lists)."""
    _check_token(x_app_token, token)
    return _buy_call(purchasing.machine_prices, machine_id)


@app.get("/api/purchases/truck-parts")
def api_truck_parts(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """บิลซื้อของ › อะไหล่รถ: the parts of the "อะไหล่รถ (ไม่ระบุคัน)" bills and the in-house jobs they went on (app/truck_parts.py; declared
    before /api/purchases/{bill_id}). The red of a piece waiting too long is the owner's alone."""
    _check_token(x_app_token, token)
    return _buy_call(truck_parts.view, purchasing.today_th(), _viewer_is_owner(x_app_token or token))


@app.put("/api/purchases/truck-parts/auto")
def api_truck_parts_auto(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The one switch: the automatic matching on / off."""
    _check_token(x_app_token, token)
    return _buy_call(truck_parts.set_auto, bool(body.get("on")))


@app.get("/api/purchases/truck-parts/lines/{line_id}")
def api_truck_part_line(line_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """One part for the "เลือกคัน / เปลี่ยนคัน" box: where its pieces are, the jobs it could be for, every truck."""
    _check_token(x_app_token, token)
    return _buy_call(truck_parts.line_choices, line_id, purchasing.today_th(), _viewer_is_owner(x_app_token or token))


@app.post("/api/purchases/truck-parts/lines/{line_id}")
def api_truck_part_decide(line_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Save what a person decided about a part: this truck / not this job / ของใช้รวม / kept as a spare (owner) / let the matching decide."""
    _check_token(x_app_token, token)
    supplied = x_app_token or token
    out = _buy_call(truck_parts.decide, line_id, body, _who(supplied), purchasing.today_th(), _viewer_is_owner(supplied))
    home.forget_part("truck_parts")
    return out


@app.get("/api/purchases/unlinked")
def api_purchase_unlinked(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """บิลซื้อของ › รอจับคู่: the stock bills' lines not matched to a stock item yet (declared before /api/purchases/{bill_id})."""
    _check_token(x_app_token, token)
    return _buy_call(purchasing.waiting_lines)


@app.post("/api/purchases/unlinked/suggest")
def api_purchase_unlinked_suggest(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """รอจับคู่: suggest the waiting lines of one more shop (the page calls this while some still have no suggestion)."""
    _check_token(x_app_token, token)
    try:
        got = _buy_call(stock_suggest.suggest_waiting)
    except RuntimeError:
        logger.exception("stock suggest failed")
        raise HTTPException(502, "ระบบแนะนำไม่สำเร็จ — เลือกเองได้ที่ “อื่นๆ” หรือลองใหม่ภายหลัง")
    return {**_buy_call(purchasing.waiting_lines), **got}


@app.post("/api/purchases/unlinked/accept")
def api_purchase_unlinked_accept(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """รอจับคู่ › ยืนยันทั้งหมดที่แน่ใจ: do what the sure suggestions of these lines say."""
    _check_token(x_app_token, token)
    return _buy_call(stock_suggest.accept_all, body.get("ids"))


@app.get("/api/purchases/{bill_id}")
def api_purchase(bill_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _buy_call(purchasing.bill_detail, bill_id)


@app.put("/api/purchases/{bill_id}")
def api_purchase_update(bill_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Edit a saved purchase bill (header, lines, what it is); the photos are not touched."""
    _check_token(x_app_token, token)
    out = _buy_call(purchasing.update_bill, bill_id, body)
    stock_suggest.suggest_soon()                              # the edited bill's lines are new lines: suggest them again
    return out


@app.delete("/api/purchases/{bill_id}")
def api_purchase_delete(bill_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    _buy_call(purchasing.delete_bill, bill_id)
    return {"ok": True}


@app.patch("/api/purchases/lines/{line_id}")
def api_purchase_line(line_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    if "accept" in body or "brand" in body or "no_brand" in body:    # รอจับคู่'s ✓ / a brand picked (or "it has none") for a suggestion (app/stock_suggest.py)
        return _buy_call(stock_suggest.act, line_id, body)
    return _buy_call(purchasing.link_line, line_id, body)


@app.get("/api/prices")
def api_prices(q: str = Query(default="", max_length=80), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _buy_call(purchasing.prices, q)


@app.get("/api/stock")
def api_stock(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _buy_call(stock.overview)


@app.post("/api/stock/items")
def api_stock_new_item(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _buy_call(stock.create_item, body)


@app.get("/api/stock/items/{item_id}/prices")
def api_stock_item_prices(item_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """One stock item's prices brand by brand and shop by shop, with its purchase history."""
    _check_token(x_app_token, token)
    return _buy_call(purchasing.item_prices, item_id)


@app.post("/api/stock/items/batch")
def api_stock_items_batch(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _buy_call(stock.create_items_batch, body)


@app.patch("/api/stock/items/{item_id}")
def api_stock_edit_item(item_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _buy_call(stock.update_item, item_id, body)


@app.post("/api/stock/sheets")
def api_stock_key_sheet(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """คีย์ใบเบิก: one weekly paper form (the ticks and the เหลือ boxes) in one go; 409 when the week was keyed already (send replace=true)."""
    _check_token(x_app_token, token)
    try:
        return _buy_call(stock.key_sheet, body)
    except stock.SheetExists as exc:
        raise HTTPException(409, str(exc))


@app.get("/api/stock/room")
def api_stock_room(date: str = Query(default="", max_length=10), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """นับทั้งห้อง: the shelf the records show on the count's date (what each row is compared with)."""
    _check_token(x_app_token, token)
    return _buy_call(stock.room_shelf, date)


@app.post("/api/stock/room")
def api_stock_room_count(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """นับทั้งห้อง: the typed counts, and (rest_match) every other item as checked and matching; 409 when the records moved meanwhile."""
    _check_token(x_app_token, token)
    try:
        return _buy_call(stock.count_room, body)
    except stock.RoomChanged as exc:
        raise HTTPException(409, str(exc))


@app.post("/api/stock/sheet.xlsx")
def api_stock_sheet_xlsx(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> Response:
    """ใบเบิกอะไหล่ประจำสัปดาห์ as an Excel file (owner, 6 Dec 2026: it prints properly from Excel). The page sends its items in its own order
    (the keying screen follows it); burmese=true adds the Burmese lines."""
    _check_token(x_app_token, token)
    from urllib.parse import quote

    from app import stock_sheet_xlsx
    printed = str(body.get("printed") or "")[:10]
    try:
        data = stock_sheet_xlsx.to_xlsx(body.get("items"), printed, bool(body.get("burmese")))
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    name = f"ใบเบิกอะไหล่ประจำสัปดาห์ {printed.replace('/', '-')}".strip() + ".xlsx"
    return Response(content=data, media_type=XLSX, headers={"Content-Disposition": f"attachment; filename=\"sheet.xlsx\"; filename*=UTF-8''{quote(name)}"})


@app.get("/api/stock/items/{item_id}/moves")
def api_stock_moves(item_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> list:
    _check_token(x_app_token, token)
    return _buy_call(stock.item_moves, item_id)


@app.post("/api/stock/moves/batch")
def api_stock_moves_batch(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _buy_call(stock.add_moves_batch, body)


@app.post("/api/stock/moves")
def api_stock_move(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _buy_call(stock.add_move, body)


@app.delete("/api/stock/moves/{move_id}")
def api_stock_move_delete(move_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    _buy_call(stock.delete_move, move_id)
    return {"ok": True}


# ------------------------------------------------------------- settings: the repair shops
def _shops_call(fn, *args, **kwargs):
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    try:
        out = fn(*args, **kwargs)
        logsource.invalidate()                 # the log folds shop names: it must read the new words
        return out
    except shops.InvalidShop as exc:
        raise HTTPException(422, str(exc))
    except shops.NotFound:
        raise HTTPException(404, "ไม่พบร้านนี้")
    except supabase.SupabaseError:
        logger.exception("shops call failed")
        raise HTTPException(502, "ทำรายการไม่สำเร็จ ลองอีกครั้ง")


@app.get("/api/settings/shops")
def api_settings_shops(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _shops_call(shops.settings)


@app.get("/api/settings/shops/test")
def api_settings_shop_test(name: str = Query(default="", max_length=200), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """What shop a bill's vendor text is, and by which word (the settings page's test box)."""
    _check_token(x_app_token, token)
    return shops.explain(name)


@app.post("/api/settings/shops")
def api_settings_new_shop(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _shops_call(shops.create, body)


@app.patch("/api/settings/shops/{shop_id}")
def api_settings_edit_shop(shop_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _shops_call(shops.update, shop_id, body)


# ------------------------------------------------------------- the manager's board
def _mgr_call(fn, *args, **kwargs):
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    try:
        return fn(*args, **kwargs)
    except mgr.InvalidTicket as exc:
        raise HTTPException(422, str(exc))
    except mgr.NotFound:
        raise HTTPException(404, "ไม่พบข้อมูลนี้")
    except supabase.SupabaseError:
        logger.exception("manager board call failed")
        raise HTTPException(502, "ทำรายการไม่สำเร็จ ลองอีกครั้ง")


@app.get("/api/mgr/board")
def api_mgr_board(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _mgr_call(mgr.board)


@app.get("/api/mgr/calendar")
def api_mgr_calendar(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The small calendar: one visit per truck / machine on its oil-change day, with what to do in the same visit."""
    _check_token(x_app_token, token)
    try:
        return calendar_plan.calendar()
    except supabase.SupabaseError as err:
        raise HTTPException(status_code=502, detail=f"ฐานข้อมูลตอบกลับผิดพลาด: {err}")


@app.post("/api/mgr/tickets")
def api_mgr_create(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _mgr_call(mgr.create_ticket, body)


@app.patch("/api/mgr/tickets/{ticket_id}")
def api_mgr_edit(ticket_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _mgr_call(mgr.edit_ticket, ticket_id, body)


@app.post("/api/mgr/tickets/{ticket_id}/action")
def api_mgr_action(ticket_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _mgr_call(mgr.act_ticket, ticket_id, str(body.get("action") or ""), body)


@app.get("/api/mgr/recurring")
def api_mgr_recurring(x_app_token: str = Header(default=""), token: str = Query(default="")) -> list:
    _check_token(x_app_token, token)
    return _mgr_call(mgr.list_recurring)


@app.post("/api/mgr/recurring")
def api_mgr_create_recurring(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _mgr_call(mgr.create_recurring, body)


@app.patch("/api/mgr/recurring/{recurring_id}")
def api_mgr_edit_recurring(recurring_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _mgr_call(mgr.edit_recurring, recurring_id, body)


@app.delete("/api/mgr/recurring/{recurring_id}")
def api_mgr_delete_recurring(recurring_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    _mgr_call(mgr.delete_recurring, recurring_id)
    return {"ok": True}


@app.get("/api/mgr/settings")
def api_mgr_settings(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The settings page: types and places (including switched-off ones) and the reminder settings."""
    _check_token(x_app_token, token)

    def load():
        ready = mgr.has_v12()
        return {"ready": ready, "types": mgr.list_types(include_inactive=True) if ready else [], "places": mgr.list_places(include_inactive=True) if ready else [],
                "settings": mgr.get_settings() if ready else mgr.DEFAULT_SETTINGS}
    return _mgr_call(load)


@app.put("/api/mgr/settings")
def api_mgr_save_settings(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _mgr_call(mgr.save_settings, body)


@app.post("/api/mgr/types")
def api_mgr_new_type(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> list:
    _check_token(x_app_token, token)
    return _mgr_call(mgr.save_type, None, body)


@app.patch("/api/mgr/types/{key}")
def api_mgr_edit_type(key: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> list:
    _check_token(x_app_token, token)
    return _mgr_call(mgr.save_type, key, body)


@app.post("/api/mgr/places")
def api_mgr_new_place(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> list:
    _check_token(x_app_token, token)
    return _mgr_call(mgr.save_place, None, body)


@app.patch("/api/mgr/places/{place_id}")
def api_mgr_edit_place(place_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> list:
    _check_token(x_app_token, token)
    return _mgr_call(mgr.save_place, place_id, body)


@app.get("/api/today")
def api_today(fresh: bool = False, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """What needs attention today -- the numbers beside the menu, the bar at the top of every page, the timed reminders."""
    _check_token(x_app_token, token)
    return _mgr_call(mgr_jobs.today_summary, fresh=fresh)


@app.get("/api/home")
def api_home(fresh: bool = False, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The home page "เช้านี้": what needs the owner today, the day's numbers, the last complete month's profit and how far each feed
    reaches -- one request (app/home.py). The owner's alone (owner, 21 Nov 2026: "it's just going to be me"): it is not a menu that can
    be ticked for someone, and the server refuses everyone else here. ?fresh=true reads everything again."""
    _check_owner(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    return home.load(fresh=fresh)


@app.get("/api/cartrack/check")
def api_cartrack_check(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Cartrack GPS, step one (owner, 29 Nov 2026): does the key in the server's settings work, how many of Cartrack's vehicles are
    trucks here, and which fields each carries. One read from Cartrack, nothing stored, the key never returned. The owner's alone."""
    _check_owner(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    from app import cartrack
    try:
        return cartrack.check()
    except cartrack.CartrackError as exc:
        raise HTTPException(422, str(exc))


@app.get("/api/cartrack/box-checks")
def api_cartrack_box_checks(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The last 7 nights of every GPS truck: km and engine hours a day, km per engine hour, and the nights that do not add up (engine
    ran but the km did not move). From what the nightly reading stored -- Cartrack is not asked. The owner's alone."""
    _check_owner(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    from app import cartrack
    return cartrack.load_box_checks()


@app.get("/api/gps/live")
def api_gps_live(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """เส้นทางรถ (GPS), owner 7 Dec 2026: where every truck is now, from Cartrack (kept 15 s, so a few open pages stay inside
    Cartrack's one call a second). No driver details. The owner's alone."""
    _check_owner(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    from app import cartrack, gps_routes
    try:
        return gps_routes.live()
    except cartrack.CartrackError as exc:
        raise HTTPException(422, str(exc))


@app.get("/api/gps/day")
def api_gps_day(vehicle_id: str, day: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """One truck's day: its trips, stops, track and its usual route (the last 30 stored days). A past day not stored yet is fetched from
    Cartrack and stored; today is fetched and not stored (kept 2 minutes). The owner's alone."""
    _check_owner(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    from datetime import date as _date
    from app import cartrack, gps_routes
    try:
        d = _date.fromisoformat(day) if day else None
    except ValueError:
        raise HTTPException(422, "วันที่ไม่ถูกต้อง")
    try:
        return gps_routes.day(vehicle_id, d)
    except cartrack.CartrackError as exc:
        raise HTTPException(422, str(exc))


@app.get("/api/universe/status")
def api_universe_status(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """GPS Universe (owner, 22 Dec 2026): the trucks whose positions the app collects itself every minute, each one's latest report,
    since when points are kept and what the collector last tripped on. The database only -- Universe is not asked. The owner's alone."""
    _check_owner(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    from app import universe
    return universe.status()


@app.get("/api/gps/status")
def api_gps_status(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """How far back the stored GPS days reach, and where the backfill is. The database only. The owner's alone."""
    _check_owner(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    from app import gps_routes
    return gps_routes.status()


@app.get("/api/gps/place")
def api_gps_place(q: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """ค้นหาจุด (owner, 10 Dec 2026): coordinates, a Google Maps link (a short one is followed) or a place name -> the point, or the
    places to choose from. The owner's alone."""
    _check_owner(x_app_token, token)
    from app import gps_near
    try:
        return gps_near.resolve(q)
    except gps_near.NearError as exc:
        raise HTTPException(422, str(exc))


@app.get("/api/gps/near")
def api_gps_near(lat: float, lng: float, days: int = 30, radius: int = 500, road: int = 1,
                 x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Whose stored route passes closest to a point (the last 30 / 60 / 90 days): how close, on how many days, at about what time, and
    the road detour (OSRM). From the stored days only -- Cartrack is not asked. The owner's alone."""
    _check_owner(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    from app import gps_near
    try:
        return gps_near.near(lat, lng, days, radius, bool(road))
    except gps_near.NearError as exc:
        raise HTTPException(422, str(exc))


@app.get("/api/gps/near-now")
def api_gps_near_now(lat: float, lng: float, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Which truck is closest to a point right now (Cartrack's live positions; road distance and time by OSRM). The owner's alone."""
    _check_owner(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    from app import cartrack, gps_near
    try:
        return gps_near.near_now(lat, lng)
    except gps_near.NearError as exc:
        raise HTTPException(422, str(exc))
    except cartrack.CartrackError as exc:
        raise HTTPException(422, str(exc))


@app.get("/api/gps/cp")
def api_gps_cp(start: str = "", end: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """รอบเข้า CP (owner 17 Dec 2026): when the trucks reached CP, by round, against the queue table and the day's CP invoices -- from
    the stored stops (app/gps_cp.py). Default: the pay month (26th-25th). The owner's alone."""
    _check_owner(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    from datetime import date as _date
    from app import gps_cp
    try:
        s = _date.fromisoformat(start) if start else None
        e = _date.fromisoformat(end) if end else None
    except ValueError:
        raise HTTPException(422, "วันที่ไม่ถูกต้อง")
    try:
        return gps_cp.report(s, e)
    except gps_cp.CpError as exc:
        raise HTTPException(422, str(exc))


@app.get("/api/gps/cp/settings")
def api_gps_cp_settings_view(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """ตารางคิว CP alone (ตั้งค่า > คิว CP แก่งคอย): the settings and the trucks to choose from. The owner's alone."""
    _check_owner(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    from app import gps_cp
    return gps_cp.settings_view()


@app.put("/api/gps/cp/settings")
def api_gps_cp_settings(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """ตารางคิว CP: the queue (truck + time per round), how often a morning truck comes back, the trips expected, the minutes counted
    late, the leave-the-plant windows. The owner's alone."""
    _check_owner(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    from app import gps_cp
    try:
        return gps_cp.save_settings(body, _who(x_app_token or token))
    except gps_cp.CpError as exc:
        raise HTTPException(422, str(exc))


@app.get("/api/gps/speed")
def api_gps_speed(start: str = "", end: str = "", branch: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """ความเร็ว · ติดเครื่อง (owner 24 Dec 2026): the trips over the speed line and the idling, a truck a row, with the year's months
    and the lists (app/gps_speed.py). Default: the last 30 stored days. The owner's alone."""
    _check_owner(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    from datetime import date as _date
    from app import gps_speed
    try:
        s = _date.fromisoformat(start) if start else None
        e = _date.fromisoformat(end) if end else None
    except ValueError:
        raise HTTPException(422, "วันที่ไม่ถูกต้อง")
    try:
        return gps_speed.report(s, e, branch=branch.strip())
    except gps_speed.SpeedError as exc:
        raise HTTPException(422, str(exc))


@app.get("/api/gps/speed/settings")
def api_gps_speed_settings_view(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """ตั้งค่า > ความเร็ว · ติดเครื่อง: the speed lines, the idling levels, the fuel estimate. The owner's alone."""
    _check_owner(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    from app import gps_speed
    return gps_speed.settings_view()


@app.put("/api/gps/speed/settings")
def api_gps_speed_settings(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_owner(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    from app import gps_speed
    try:
        return gps_speed.save_settings(body, _who(x_app_token or token))
    except gps_speed.SpeedError as exc:
        raise HTTPException(422, str(exc))


def _pins_call(fn):
    """ตำแหน่งร้าน (app/shop_pins.py): owner only, its Thai errors as 422."""
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    from app import shop_pins
    try:
        return fn(shop_pins)
    except shop_pins.PinError as exc:
        raise HTTPException(422, str(exc))


def _pins_day(day: str):
    from datetime import date as _date
    try:
        return _date.fromisoformat(day) if day else None
    except ValueError:
        raise HTTPException(422, "วันที่ไม่ถูกต้อง")


@app.get("/api/gps/shops")
def api_gps_shops(route_id: int = 0, day: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """ตำแหน่งร้าน (owner 17-18 Dec 2026): a route's shops, where the driver's LINE check-ins put them, the pins confirmed, and one day's
    check-ins against the truck's GPS. The owner's alone."""
    _check_owner(x_app_token, token)
    d = _pins_day(day)
    return _pins_call(lambda sp: sp.report(route_id or None, d))


@app.post("/api/gps/shops/confirm")
def api_gps_shops_confirm(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """ยืนยัน: the shops' ready spots become their pins ({"customer_ids": [...]}). The owner's alone."""
    _check_owner(x_app_token, token)
    return _pins_call(lambda sp: sp.confirm(body.get("customer_ids") or [], _who(x_app_token or token)))


@app.put("/api/gps/shops/pin")
def api_gps_shops_pin(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """ย้ายหมุด ({"customer_id", "lat", "lng"}) or ล้างหมุด (no lat / lng). The owner's alone."""
    _check_owner(x_app_token, token)
    try:
        cid = int(body.get("customer_id"))
    except (TypeError, ValueError):
        raise HTTPException(422, "ไม่ได้เลือกร้าน")
    return _pins_call(lambda sp: sp.set_pin(cid, body.get("lat"), body.get("lng"), _who(x_app_token or token)))


@app.put("/api/gps/shops/checkin/{checkin_id}")
def api_gps_shops_checkin(checkin_id: int, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """เลือกร้าน for a driver's message ({"customer_id"}), or set it aside ({"ignored": true}). The owner's alone."""
    _check_owner(x_app_token, token)
    return _pins_call(lambda sp: sp.edit_checkin(checkin_id, body, _who(x_app_token or token)))


@app.put("/api/gps/shops/driver")
def api_gps_shops_driver(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """A driver's LINE account -> their route ({"user_id", "route_id", "display_name"}; route_id null unlinks; "not_driver": true hides an
    account that is not a driver). The owner's alone."""
    _check_owner(x_app_token, token)
    return _pins_call(lambda sp: sp.link_driver(body.get("user_id"), body.get("route_id"), body.get("display_name"), _who(x_app_token or token),
                                                bool(body.get("not_driver"))))


@app.post("/api/gps/shops/regps")
def api_gps_shops_regps(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """อ่าน GPS: that route's truck's day read from Cartrack now (today too) and its check-ins placed again. The owner's alone."""
    _check_owner(x_app_token, token)
    d = _pins_day(str(body.get("day") or ""))
    if d is None:
        raise HTTPException(422, "ไม่ได้เลือกวัน")
    try:
        rid = int(body.get("route_id"))
    except (TypeError, ValueError):
        raise HTTPException(422, "ไม่ได้เลือกรถสาย")
    return _pins_call(lambda sp: sp.regps(rid, d))


@app.get("/api/gps/map-config")
def api_gps_map_config(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Which map the GPS page draws on (owner, 07/12/2026: Google Maps): the Google Maps browser key from GOOGLE_MAPS_KEY, or ""
    when there is none (the page then keeps OpenStreetMap). Nothing else is asked. The owner's alone."""
    _check_owner(x_app_token, token)
    return {"google_key": settings.google_maps_key or ""}


@app.post("/api/cartrack/reading")
def api_cartrack_reading(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Takes today's Cartrack odometer reading now (the app also does it every night at 23:30) and writes the km since each truck's
    previous reading. The owner's alone."""
    _check_owner(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    from app import cartrack
    try:
        return cartrack.take_reading()
    except cartrack.CartrackError as exc:
        raise HTTPException(422, str(exc))


@app.get("/api/home/trends")
def api_home_trends(fresh: bool = False, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The home page's two charts (daily route sales, monthly profit by branch), asked for after the first paint. The owner's alone,
    like /api/home."""
    _check_owner(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    return home.trends(fresh=fresh)


@app.get("/api/plan/options")
def api_plan_options(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _plan_call(service_plan.options)


@app.get("/api/plan/overview")
def api_plan_overview(branch: str = "", vehicle_class: str = "", as_of: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _plan_call(lambda: service_plan.overview(branch, vehicle_class, today=service_plan.parse_as_of(as_of)))


@app.get("/api/plan/vehicles/{vehicle_id}")
def api_plan_vehicle(vehicle_id: str, as_of: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _plan_call(lambda: service_plan.vehicle_detail(vehicle_id, today=service_plan.parse_as_of(as_of)))


@app.get("/api/plan/reminders")
def api_plan_reminders(as_of: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """What the car-maintenance reminders would say on a day (today, or one the look-ahead slider picked). Sends nothing."""
    _check_token(x_app_token, token)
    return _plan_call(lambda: service_plan.reminder_preview(today=service_plan.parse_as_of(as_of)))


@app.get("/api/plan/reminder-settings")
def api_plan_reminder_settings(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _plan_call(service_plan.reminder_settings)


@app.put("/api/plan/reminder-settings")
def api_plan_save_reminder_settings(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _plan_call(service_plan.save_reminder_settings, body)


@app.post("/api/plan/snooze")
def api_plan_snooze(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Do not remind about this item of this truck for the next N days."""
    _check_token(x_app_token, token)
    return _plan_call(service_plan.snooze, body)


@app.delete("/api/plan/snooze")
def api_plan_clear_snooze(vehicle_id: str, item_key: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _plan_call(service_plan.clear_snooze, vehicle_id, item_key)


@app.post("/api/plan/records")
def api_plan_add_records(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> list:
    _check_token(x_app_token, token)
    return _plan_call(service_plan.add_records, body)


@app.delete("/api/plan/records/{record_id}")
def api_plan_delete_record(record_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    _plan_call(service_plan.delete_record, record_id)
    return {"ok": True}


@app.post("/api/plan/readings")
def api_plan_add_reading(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _plan_call(service_plan.add_reading, body)


@app.get("/api/plan/odometer-sheet")
def api_plan_odometer_sheet(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """จดเลขไมล์: every truck with its latest odometer and the figure it should read about now."""
    _check_token(x_app_token, token)
    return _plan_call(service_plan.odometer_sheet)


@app.get("/api/plan/odometer-pending")
def api_plan_odometer_pending(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """จดเลขไมล์: the odometers read from fuel bill photos, waiting for a person to confirm them (app/truck_km.py)."""
    _check_token(x_app_token, token)
    return _plan_call(truck_km.pending)


@app.post("/api/plan/odometer-pending")
def api_plan_odometer_confirm(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """One truck's month confirmed: {vehicle_id, month, readings: [{id, km}]}; a blank km = misread, not used."""
    _check_token(x_app_token, token)
    return _plan_call(truck_km.confirm, body)


@app.get("/api/plan/truck-km/{vehicle_id}")
def api_plan_truck_km(vehicle_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The truck page's กม. และน้ำมัน รายเดือน: km, litres and km per litre by pay month."""
    _check_token(x_app_token, token)
    return _plan_call(truck_km.truck_months, vehicle_id)


@app.post("/api/plan/readings/bulk")
def api_plan_readings_bulk(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Many odometer readings at once (all or nothing; a figure lower than the truck's last one is refused)."""
    _check_token(x_app_token, token)
    return _plan_call(service_plan.add_readings, body)


@app.delete("/api/plan/readings/{reading_id}")
def api_plan_delete_reading(reading_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    _plan_call(service_plan.delete_reading, reading_id)
    return {"ok": True}


@app.get("/api/plan/intervals")
def api_plan_intervals(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _plan_call(service_plan.settings)


@app.put("/api/plan/groups")
def api_plan_set_group(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _plan_call(service_plan.set_group, body)


@app.delete("/api/plan/groups")
def api_plan_reset_group(code: str = Query(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _plan_call(service_plan.reset_group, code)


@app.put("/api/plan/vehicle-groups")
def api_plan_vehicle_groups(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Which truck follows which group: the settings page saves several trucks at once."""
    _check_token(x_app_token, token)
    return _plan_call(service_plan.set_vehicle_groups, body)


@app.put("/api/plan/vehicles/{vehicle_id}/group")
def api_plan_vehicle_group(vehicle_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _plan_call(service_plan.set_vehicle_group, {"vehicle_id": vehicle_id, "group_code": body.get("group_code")})


@app.put("/api/plan/intervals")
def api_plan_set_interval(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _plan_call(service_plan.set_interval, body)


@app.delete("/api/plan/intervals")
def api_plan_reset_interval(vehicle_class: str, item_key: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    return _plan_call(service_plan.reset_interval, vehicle_class, item_key)


@app.get("/api/drivers")
def api_drivers(include_inactive: bool = False, x_app_token: str = Header(default=""), token: str = Query(default="")) -> list:
    _check_token(x_app_token, token)
    return _fleet_call(fleet.list_drivers, include_inactive)


DRIVER_MOVED = "คนขับจัดการที่หน้า พนักงาน แล้ว — เพิ่ม/แก้ไขที่นั่น (ตำแหน่ง พนักงานขับรถสาย / หน้าโรง) ระบบสร้างและอัปเดตข้อมูลคนขับให้เอง"


@app.post("/api/drivers")
def api_create_driver(body: dict = Body(default={}), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    raise HTTPException(410, DRIVER_MOVED)


@app.patch("/api/drivers/{driver_id}")
def api_edit_driver(driver_id: str, body: dict = Body(default={}), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    _check_token(x_app_token, token)
    raise HTTPException(410, DRIVER_MOVED)


@app.get("/api/vehicles/{vehicle_id}/events")
def api_vehicle_events(vehicle_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> list:
    """One truck's confirmed repair events, newest first, each with a one-line preview."""
    _check_token(x_app_token, token)
    return _history_call(history.vehicle_events, vehicle_id)


@app.get("/api/vehicles/{vehicle_id}/mileage")
def api_vehicle_mileage(vehicle_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> list:
    """Every odometer reading on this truck's confirmed bills (for the mileage box: what came before and after this bill)."""
    _check_token(x_app_token, token)
    return _history_call(history.vehicle_mileage, vehicle_id)


@app.get("/api/events/{event_id}")
def api_event(event_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """One confirmed event in full: header, every line, files, and the board requests it closed -- and, for its oil / fluid lines,
    whether each is เติม or เปลี่ยนใหม่ (the owner's choice or the guess: service_plan.bill_fluids). Reads only."""
    _check_token(x_app_token, token)
    ready = _history_call(service_plan.has_v105)          # a failed probe is a 502 like the bill itself, never "v105 not run" (that hides the choices)
    d = _history_call(history.event_detail, event_id, ready)
    d["fluid"] = service_plan.event_fluids(d["lines"], d["event"].get("source"), ready=ready,
                                           rule_set=service_plan.vehicle_rule_set(d["event"].get("vehicle_id")))
    d["parts"] = {"parts": [], "total": 0}
    if d["event"].get("source") == "manual":              # a job done in the factory: the shop parts that went on it (app/truck_parts.py)
        try:
            d["parts"] = truck_parts.event_parts(d["event"]["id"], purchasing.today_th())
        except supabase.SupabaseError:
            logger.exception("truck parts of an event failed")
    return d


@app.patch("/api/events/{event_id}/lines/{line_id}/fluid")
def api_event_line_fluid(event_id: str, line_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The owner's เติม / เปลี่ยนใหม่ for one oil / fluid line of a saved bill ({"action": "topup" | "change" | null = back to the guess}).
    Whoever may edit bills may set it (the bill menus' /api/events). Only เปลี่ยนใหม่ resets the item in the maintenance plan."""
    _check_token(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    try:
        out = service_plan.set_fluid_action(event_id, line_id, (body or {}).get("action"))
    except service_plan.NeedsSchema as exc:
        raise HTTPException(503, str(exc))
    except service_plan.InvalidPlan as exc:
        raise HTTPException(422, str(exc))
    except service_plan.NotFound:
        raise HTTPException(404, "ไม่พบรายการนี้")
    except supabase.SupabaseError:
        logger.exception("saving a fluid line's top-up / change failed")
        raise HTTPException(502, "บันทึกไม่สำเร็จ ลองอีกครั้ง")
    logsource.invalidate()
    home.forget_part("plan")                   # the home page's copy of the plan follows at once
    return out


@app.delete("/api/events/{event_id}")
def api_delete_event(event_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Deletes a record that was entered by hand (never a bill, never one that closed a board request)."""
    _check_token(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    try:
        events.delete_event(event_id)
        logsource.invalidate()
    except events.InvalidEvent as exc:
        raise HTTPException(422, str(exc))
    except events.EventNotFound:
        raise HTTPException(404, "ไม่พบรายการนี้")
    except supabase.SupabaseError:
        logger.exception("deleting event failed")
        raise HTTPException(502, "ลบไม่สำเร็จ ลองอีกครั้ง")
    return {"ok": True}


def _file_call(fn, *args, **kwargs):
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    try:
        result = fn(*args, **kwargs)
        logsource.invalidate()
        return result
    except events.InvalidEvent as exc:
        raise HTTPException(422, str(exc))
    except events.EventNotFound:
        raise HTTPException(404, "ไม่พบรายการนี้")
    except supabase.SupabaseError:
        logger.exception("bill file change failed")
        raise HTTPException(502, "บันทึกไฟล์ไม่สำเร็จ ลองอีกครั้ง")


@app.post("/api/events/{event_id}/files")
def api_event_add_files(event_id: str, files: list[UploadFile] = File(...), kind: str = Form(default="reference_photo"),
                        skip_same: bool = Form(default=False),
                        x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Adds photos / PDFs to a saved bill (kept with it; nothing is read from them). Any number of files. skip_same: a file the bill
    already has is passed over instead of refusing the lot (the pages send a big drop a few files at a time, and may send one again)."""
    _check_token(x_app_token, token)
    return {"files": _file_call(events.add_files, event_id, _read_uploads(files), kind, skip_same=skip_same)}


@app.delete("/api/events/{event_id}/files/{attachment_id}")
def api_event_remove_file(event_id: str, attachment_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Takes one photo / PDF off a saved bill."""
    _check_token(x_app_token, token)
    _file_call(events.remove_file, event_id, attachment_id)
    return {"ok": True}


@app.patch("/api/events/{event_id}")
def api_update_event(event_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Edits a saved event (header, truck, and a full replacement of its lines) atomically."""
    _check_token(x_app_token, token)
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    try:
        events.update_event(event_id, body)
        logsource.invalidate()
    except events.InvalidEvent as exc:
        raise HTTPException(422, str(exc))
    except events.EventNotFound:
        raise HTTPException(404, "ไม่พบรายการนี้")
    except events.MigrationMissing:
        raise HTTPException(503, "ยังแก้ไขไม่ได้ — ต้องรันไฟล์ schema_v4.sql ใน Supabase ก่อน")
    except supabase.SupabaseError:
        logger.exception("updating event failed")
        raise HTTPException(502, "บันทึกการแก้ไขไม่สำเร็จ ลองอีกครั้ง (ข้อมูลที่แก้ยังอยู่ในหน้านี้)")
    return {"ok": True}


class SummarizeLine(BaseModel):
    description: str = Field(default="", max_length=500)
    category: str | None = Field(default=None, max_length=50)
    quantity: float | None = None
    unit: str | None = Field(default=None, max_length=50)


class SummarizeRequest(BaseModel):
    lines: list[SummarizeLine] = Field(max_length=80)
    performed_by: str | None = Field(default=None, max_length=200)


@app.post("/api/summarize")
def api_summarize(body: SummarizeRequest, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Drafts the one-line summary from the lines currently on the edit form. Nothing is saved."""
    _check_token(x_app_token, token)
    if not settings.anthropic_api_key:
        raise HTTPException(503, "ANTHROPIC_API_KEY is not configured on the server")
    text = summarize.summarize([l.model_dump() for l in body.lines], {"performed_by": body.performed_by})
    if not text:
        raise HTTPException(502, "ให้ AI สรุปไม่สำเร็จ พิมพ์เองหรือลองอีกครั้ง")
    return {"summary": text}


# ------------------------------------------------------------ maintenance log
def _log_filters(q, date_from, date_to, branch, vehicle_id, shop, category, status, source, min_cost, max_cost, review) -> dict:
    return {"q": q, "date_from": date_from, "date_to": date_to, "branch": branch, "vehicle_id": vehicle_id, "shop": shop, "category": category,
            "status": status, "source": source, "min_cost": min_cost, "max_cost": max_cost, "review": review}


def _log_rows():
    if not supabase.configured():
        raise HTTPException(503, "Supabase is not configured on the server")
    try:
        return logsource.load_rows()
    except supabase.SupabaseError:
        logger.exception("log query failed")
        raise HTTPException(502, "โหลดสมุดงานซ่อมไม่สำเร็จ ลองอีกครั้ง")


@app.get("/api/log")
def api_log(
    q: str = "", date_from: str = "", date_to: str = "", branch: str = "", vehicle_id: str = "", shop: str = "", category: str = "",
    status: str = "all", source: str = "", min_cost: str = "", max_cost: str = "", review: str = "",
    sort: str = "date_desc", limit: int = 50, offset: int = 0,
    x_app_token: str = Header(default=""), token: str = Query(default=""),
) -> dict:
    """The maintenance log: every repair job (saved bills and manual entries, plus requests that have no record),
    filtered, sorted and paged, with totals over all matches and the choices for the filter drop-downs."""
    _check_token(x_app_token, token)
    rows = _log_rows()
    res = logbook.query(rows, _log_filters(q, date_from, date_to, branch, vehicle_id, shop, category, status, source, min_cost, max_cost, review),
                        sort=sort, limit=limit, offset=offset)
    res["facets"] = logbook.facets(rows)
    return res


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _report_year(year: str) -> int:
    """The year asked for: ค.ศ. (2026) or พ.ศ. (2569) both work; blank = this year."""
    if not year.strip():
        return repair_requests.today_bangkok().year
    try:
        y = int(year)
    except ValueError:
        raise HTTPException(status_code=400, detail="ปีไม่ถูกต้อง")
    y = y - 543 if y > 2400 else y
    if not 2000 <= y <= 2100:
        raise HTTPException(status_code=400, detail="ปีไม่ถูกต้อง")
    return y


def _branch_tag(branch) -> str:
    """-SRB / -KK after a machine file's name (the header must stay plain ASCII; the page names the download in Thai itself)."""
    return f"-{machine_reports.BRANCH_CODE[branch]}" if branch in machine_reports.BRANCH_CODE else ""


@app.get("/api/machine-files/report.xlsx")
def api_machine_report(year: str = "", branch: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")):
    """รายงานซ่อมบำรุงเครื่องจักรประจำปี (for officials): status page, month-by-month sheets, every report of the year. ?branch= one
    branch's machines only (owner, 25 Dec 2026: one file per branch)."""
    _check_token(x_app_token, token)
    y = _report_year(year)
    b = branch.strip() or None
    try:
        body = machine_reports.yearly_report(y, today=repair_requests.today_bangkok(), branch=b)
    except supabase.SupabaseError as err:
        raise HTTPException(status_code=502, detail=f"ฐานข้อมูลตอบกลับผิดพลาด: {err}")
    return Response(content=body, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="machine-report-{y + 543}{_branch_tag(b)}.xlsx"'})


@app.get("/api/machine-files/pm-list.xlsx")
def api_machine_pm_list(year: str = "", branch: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")):
    """แผน PM: one A4 page of the plan (what, how often, which machine) to show outside parties; no done / not-done marks. ?branch= one
    branch's machines only."""
    _check_token(x_app_token, token)
    y = _report_year(year)
    b = branch.strip() or None
    try:
        body = machine_reports.pm_list(y, branch=b)
    except supabase.SupabaseError as err:
        raise HTTPException(status_code=502, detail=f"ฐานข้อมูลตอบกลับผิดพลาด: {err}")
    return Response(content=body, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="pm-plan-{y + 543}{_branch_tag(b)}.xlsx"'})


@app.get("/api/log.csv")
def api_log_csv(
    q: str = "", date_from: str = "", date_to: str = "", branch: str = "", vehicle_id: str = "", shop: str = "", category: str = "",
    status: str = "all", source: str = "", min_cost: str = "", max_cost: str = "", review: str = "", sort: str = "date_desc",
    x_app_token: str = Header(default=""), token: str = Query(default=""),
):
    """The same filters as /api/log, every match, as a spreadsheet file."""
    _check_token(x_app_token, token)
    hits = logbook.matches(_log_rows(), _log_filters(q, date_from, date_to, branch, vehicle_id, shop, category, status, source, min_cost, max_cost, review), sort=sort)
    body = "\ufeff" + logbook.to_csv(hits)           # BOM so Excel reads the Thai text
    return Response(content=body, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="maintenance-log-{repair_requests.today_bangkok().isoformat()}.csv"'})



# ------------------------------------------------------------------ รถสาย · ใบขาย: the driver's phone page (/d/) and the office side
# The driver's page has its own sign-in (name + 4-digit PIN once per phone, then a long token in X-Driver-Token); it never sees the
# office token. app/route_sales.py holds the rules.
def _route_call(fn, *args, **kwargs):
    from app import route_sales
    if not supabase.configured():
        raise HTTPException(503, "ระบบยังไม่พร้อม")
    try:
        return fn(*args, **kwargs)
    except route_sales.RouteSalesError as exc:
        if str(exc) == "signin":
            raise HTTPException(401, "signin")
        raise HTTPException(422, str(exc))
    except supabase.SupabaseError:
        logger.exception("route sales call failed")
        raise HTTPException(502, "ระบบขัดข้อง ลองใหม่อีกครั้ง")


@app.get("/d", include_in_schema=False)
def driver_redirect() -> RedirectResponse:
    return RedirectResponse("/d/")


@app.get("/d/", include_in_schema=False)
def driver_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "driver.html")


@app.get("/d/sw.js", include_in_schema=False)
def driver_sw() -> FileResponse:
    return FileResponse(STATIC_DIR / "driver-sw.js", media_type="application/javascript", headers={"Service-Worker-Allowed": "/d/"})


@app.get("/api/d/drivers")
def api_driver_names() -> dict:
    from app import route_sales
    return {"drivers": _route_call(route_sales.drivers_for_login)}


@app.post("/api/d/login")
def api_driver_login(body: dict = Body(...), user_agent: str = Header(default="")) -> dict:
    from app import route_sales
    try:
        driver_id = int(body.get("driver_id"))
    except (TypeError, ValueError):
        raise HTTPException(422, "เลือกชื่อก่อน")
    return {"token": _route_call(route_sales.login, driver_id, str(body.get("pin") or ""), user_agent)}


@app.get("/api/d/me")
def api_driver_me(day: str = "", x_driver_token: str = Header(default="")) -> dict:
    from app import route_sales
    from datetime import date as _date
    driver = _route_call(route_sales.driver_for_token, x_driver_token)
    try:
        d = _date.fromisoformat(day) if day else None
    except ValueError:
        raise HTTPException(422, "วันที่ไม่ถูกต้อง")
    return _route_call(route_sales.bootstrap, driver, d)


@app.put("/api/d/day")
def api_driver_day(body: dict = Body(...), x_driver_token: str = Header(default="")) -> dict:
    from app import route_sales
    driver = _route_call(route_sales.driver_for_token, x_driver_token)
    try:
        rev = int(body.get("rev"))
    except (TypeError, ValueError):
        raise HTTPException(422, "ข้อมูลไม่ถูกต้อง")
    return _route_call(route_sales.save_day, driver, str(body.get("day") or ""), rev, body.get("doc") or {})


@app.put("/api/d/order")
def api_driver_order(body: dict = Body(...), x_driver_token: str = Header(default="")) -> dict:
    """The driver orders ice for tomorrow (or today)."""
    from app import route_sales
    driver = _route_call(route_sales.driver_for_token, x_driver_token)
    return _route_call(route_sales.driver_order, driver, str(body.get("day") or ""), body.get("q") or {})


@app.get("/api/ice-orders")
def api_ice_orders(day: str = "", branch: str = "สระบุรี", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """ยอดสั่งน้ำแข็ง: every truck's order for a day (tomorrow without one)."""
    from datetime import timedelta

    from app import route_sales
    _check_token(x_app_token, token)
    return _route_call(route_sales.orders_for, _sheet_day(day) or route_sales.today() + timedelta(days=1), branch)


@app.put("/api/ice-orders/{route_id}")
def api_ice_order_save(route_id: int, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The office writes a truck's order (taken on paper / by phone)."""
    from app import route_sales
    _check_token(x_app_token, token)
    day = _sheet_day(str(body.get("day") or ""))
    if not day:
        raise HTTPException(400, "วันที่ไม่ถูกต้อง")
    return _route_call(route_sales.save_order, route_id, day, body.get("q") or {}, _who(x_app_token or token), body.get("note"))


# --------------------------------------------------------------------------------------------- น้ำมันเงินสด (app/cash_fuel.py)
def _fuel_call(fn, *args, **kwargs):
    from app import cash_fuel
    if not supabase.configured():
        raise HTTPException(503, "ระบบยังไม่พร้อม")
    try:
        return fn(*args, **kwargs)
    except cash_fuel.CashFuelError as exc:
        raise HTTPException(400, str(exc))
    except supabase.SupabaseError:
        logger.exception("cash fuel")
        raise HTTPException(502, "บันทึก / โหลดไม่สำเร็จ ลองใหม่อีกครั้ง")


@app.get("/api/cash-fuel")
def api_cash_fuel(month: str = "", branch: str = "สระบุรี", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import cash_fuel, route_sales
    _check_token(x_app_token, token)
    if not re.fullmatch(r"\d{4}-\d{2}", month or ""):
        month = f"{route_sales.today():%Y-%m}"      # the month being closed stays on until the calendar month ends (owner, 26 Nov 2026)
    return _fuel_call(lambda: cash_fuel.month_view(cash_fuel.check_branch(branch), month))


@app.post("/api/cash-fuel/pages")
def api_cash_fuel_pages(files: list[UploadFile] = File(...), branch: str = Form(default="สระบุรี"), x_app_token: str = Header(default=""),
                        token: str = Query(default="")) -> dict:
    """Photos of the handwritten รายการเบิก pages: read twice by Claude, the fuel lines kept."""
    from app import cash_fuel
    _check_token(x_app_token, token)
    return _fuel_call(lambda: cash_fuel.add_pages(_read_uploads(files, 10), cash_fuel.check_branch(branch), _who(x_app_token or token)))


@app.get("/api/cash-fuel/pages/{page_id}")
def api_cash_fuel_page(page_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """One page to check against its photo."""
    from app import cash_fuel
    _check_token(x_app_token, token)
    return _fuel_call(cash_fuel.page_detail, page_id)


@app.post("/api/cash-fuel/pages/{page_id}/confirm")
def api_cash_fuel_page_confirm(page_id: int, body: dict = Body(default={}), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import cash_fuel
    _check_token(x_app_token, token)
    return _fuel_call(cash_fuel.confirm_page, page_id, _who(x_app_token or token), bool(body.get("confirmed", True)))


@app.post("/api/cash-fuel/pages/{page_id}/branch")
def api_cash_fuel_page_move(page_id: int, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """A page uploaded under the wrong branch, moved (its lines made again from what was read; not read again)."""
    from app import cash_fuel
    _check_token(x_app_token, token)
    return _fuel_call(cash_fuel.move_page, page_id, str(body.get("branch") or ""))


@app.get("/api/cash-fuel/pages/{page_id}/image")
def api_cash_fuel_page_image(page_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> Response:
    from app import cash_fuel
    _check_token(x_app_token, token)
    data, mime = _fuel_call(cash_fuel.page_image, page_id)
    return Response(content=data, media_type=mime, headers={"Cache-Control": "private, max-age=3600"})


@app.delete("/api/cash-fuel/pages/{page_id}")
def api_cash_fuel_page_delete(page_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import cash_fuel
    _check_token(x_app_token, token)
    return _fuel_call(cash_fuel.delete_page, page_id)


@app.post("/api/cash-fuel/lines")
def api_cash_fuel_line_add(body: dict = Body(...), branch: str = "สระบุรี", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import cash_fuel
    _check_token(x_app_token, token)
    return _fuel_call(lambda: cash_fuel.add_line(cash_fuel.check_branch(branch), body))


@app.patch("/api/cash-fuel/lines/{line_id}")
def api_cash_fuel_line(line_id: int, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import cash_fuel
    _check_token(x_app_token, token)
    return _fuel_call(cash_fuel.update_line, line_id, body)


@app.delete("/api/cash-fuel/lines/{line_id}")
def api_cash_fuel_line_delete(line_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import cash_fuel
    _check_token(x_app_token, token)
    return _fuel_call(cash_fuel.delete_line, line_id)


# --------------------------------------------------------------------------------------------- เบิกกลางเดือน (app/advances.py, owner 7 Dec 2026)
def _adv_call(fn, *args, **kwargs):
    from app import advances
    if not supabase.configured():
        raise HTTPException(503, "ระบบยังไม่พร้อม")
    try:
        return fn(*args, **kwargs)
    except advances.AdvanceNotReady as exc:
        raise HTTPException(503, str(exc))
    except advances.AdvanceDenied as exc:
        raise HTTPException(403, str(exc))
    except advances.AdvanceError as exc:
        raise HTTPException(400, str(exc))
    except supabase.SupabaseError:
        logger.exception("advances")
        raise HTTPException(502, "บันทึก / โหลดไม่สำเร็จ ลองใหม่อีกครั้ง")


def _viewer_is_owner(supplied: str) -> bool:
    """The owner (access code, or a sign-in with the owner role) -- the only one who sees the earned figure and may allow an advance."""
    return _is_owner(supplied) or (supplied.startswith("u_") and users.is_owner_user(users.session_user(supplied)))


@app.get("/api/advances")
def api_advances(month: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The month's two sheets (drivers, FOH), made the first time the month is opened."""
    from app import advances, mgr
    _check_token(x_app_token, token)
    return _adv_call(advances.month_view, month, mgr.today_th(), _viewer_is_owner(x_app_token or token))


@app.patch("/api/advances/rows/{row_id}")
def api_advance_row(row_id: int, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import advances, mgr
    _check_token(x_app_token, token)
    supplied = x_app_token or token
    return _adv_call(advances.update_row, row_id, body, _who(supplied), mgr.today_th(), _viewer_is_owner(supplied))


@app.post("/api/advances/{sheet_id}/confirm")
def api_advance_confirm(sheet_id: int, unread_ok: int = Query(default=0), x_app_token: str = Header(default=""),
                        token: str = Query(default="")) -> dict:
    from app import advances, mgr
    _check_token(x_app_token, token)
    supplied = x_app_token or token
    return _adv_call(advances.confirm, sheet_id, _who(supplied), mgr.today_th(), _viewer_is_owner(supplied), bool(unread_ok))


@app.post("/api/advances/{sheet_id}/reopen")
def api_advance_reopen(sheet_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """แก้ไขอีกครั้ง: the owner only."""
    from app import advances, mgr
    _check_owner(x_app_token, token)
    return _adv_call(advances.reopen, sheet_id, mgr.today_th(), True)


def _check_call(fn, *args, **kwargs):
    from app import advance_check
    if not supabase.configured():
        raise HTTPException(503, "ระบบยังไม่พร้อม")
    try:
        return fn(*args, **kwargs)
    except advance_check.CheckError as exc:
        raise HTTPException(400, str(exc))
    except supabase.SupabaseError:
        logger.exception("advance check sheet")
        raise HTTPException(502, "โหลดไม่สำเร็จ ลองใหม่อีกครั้ง")


@app.get("/api/advances/check-sheet")
def api_advance_check(month: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """ใบตรวจก่อนรับเงินเบิก (app/advance_check.py, owner 17 Dec 2026): per branch how many drivers draw this pay month and who does not."""
    from app import advance_check, mgr
    _check_token(x_app_token, token)
    return _check_call(advance_check.view, month, mgr.today_th())


@app.get("/api/advances/check-sheet.xlsx")
def api_advance_check_file(month: str = "", fields: str | None = None, x_app_token: str = Header(default=""),
                           token: str = Query(default="")) -> Response:
    """The paper: a tab a branch, a row a driver who draws; ล้างรถ plus the ticked columns (fields=water,mileage,licence; none = ล้างรถ only)."""
    from urllib.parse import quote

    from app import advance_check, mgr
    _check_token(x_app_token, token)
    data, name = _check_call(advance_check.file, month, mgr.today_th(), fields)
    return Response(content=data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename=check.xlsx; filename*=UTF-8''{quote(name)}",
                             "Cache-Control": "private, no-store"})


@app.get("/api/advances/{sheet_id}/form.xlsx")
def api_advance_form(sheet_id: int, filled: int = 0, x_app_token: str = Header(default=""), token: str = Query(default="")) -> Response:
    """The printable paper: blank (filled=0) or with the amounts (filled=1)."""
    from urllib.parse import quote

    from app import advances, mgr
    _check_token(x_app_token, token)
    data, name = _adv_call(advances.form_file, sheet_id, bool(filled), mgr.today_th())
    return Response(content=data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename=advance.xlsx; filename*=UTF-8''{quote(name)}"})


@app.post("/api/advances/{sheet_id}/scan")
def api_advance_scan(sheet_id: int, files: list[UploadFile] = File(...), hold: int = Query(default=0),
                     x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The scan of the filled-in paper (photos or PDF): stored, then read twice by Claude in the background (poll GET until it is done).
    Any number of files; hold=1 = a part of a big drop that is not its last: stored, read with the last."""
    from app import advances
    _check_token(x_app_token, token)
    return _adv_call(advances.add_scan, sheet_id, _read_uploads(files), _who(x_app_token or token), hold=bool(hold))


@app.post("/api/advances/{sheet_id}/reread")
def api_advance_reread(sheet_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """อ่านใหม่: the pages of the scan no read got through (failed, or the read died with the server), read again in the background."""
    from app import advances
    _check_token(x_app_token, token)
    return _adv_call(advances.reread, sheet_id, _who(x_app_token or token))


@app.get("/api/advances/{sheet_id}/scan/{n}")
def api_advance_scan_page(sheet_id: int, n: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> Response:
    from app import advances
    _check_token(x_app_token, token)
    data = _adv_call(advances.scan_image, sheet_id, n)
    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


# --------------------------------------------------------------------------------------------- เจ้าหนี้ร้านค้า (13 Nov 2026)
def _pay_call(fn, *args, **kwargs):
    from app import payables
    if not supabase.configured():
        raise HTTPException(503, "ระบบยังไม่พร้อม")
    try:
        return fn(*args, **kwargs)
    except payables.PayablesError as exc:
        raise HTTPException(400, str(exc))
    except supabase.SupabaseError:
        logger.exception("payables")
        raise HTTPException(502, "บันทึก / โหลดไม่สำเร็จ ลองใหม่อีกครั้ง")


# ---------------------------------------------------- บิลซันฟู้ด -- app/sunfood.py (owner, 15 Dec 2026)
def _sf_call(fn, *args):
    from app import sunfood
    if not supabase.configured():
        raise HTTPException(503, "ระบบยังไม่พร้อม")
    try:
        return fn(*args)
    except sunfood.SunfoodError as exc:
        raise HTTPException(400, str(exc))
    except supabase.SupabaseError:
        logger.exception("sunfood")
        raise HTTPException(502, "บันทึก / โหลดไม่สำเร็จ ลองใหม่อีกครั้ง")


@app.get("/api/sunfood")
def api_sunfood(period: str = Query(default=""), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """A period (26th to 25th) of ซันฟู้ด's notes, its checks and totals, the next numbers, and the billed months."""
    from app import sunfood
    _check_token(x_app_token, token)
    return _sf_call(sunfood.view, period)


@app.post("/api/sunfood/notes")
def api_sunfood_add(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import sunfood
    _check_token(x_app_token, token)
    return _sf_call(sunfood.add, body, _who(x_app_token or token))


@app.put("/api/sunfood/notes/{row_id}")
def api_sunfood_update(row_id: int, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import sunfood
    _check_token(x_app_token, token)
    return _sf_call(sunfood.update, row_id, body, _who(x_app_token or token))


@app.delete("/api/sunfood/notes/{row_id}")
def api_sunfood_delete(row_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import sunfood
    _check_token(x_app_token, token)
    _sf_call(sunfood.delete, row_id, _who(x_app_token or token))
    return {"ok": True}


@app.post("/api/sunfood/bill")
def api_sunfood_bill(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """ออกใบวางบิล + ใบกำกับภาษี for a period: numbers given, the tax invoice booked, the notes locked."""
    from app import sunfood
    _check_token(x_app_token, token)
    return _sf_call(sunfood.make_bill, str(body.get("period") or ""), _who(x_app_token or token))


@app.delete("/api/sunfood/bill/{bill_id}")
def api_sunfood_undo(bill_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Take a bill back -- the owner only (the notes open again, the tax invoice row goes; logged)."""
    from app import sunfood
    _check_owner(x_app_token, token)
    _sf_call(sunfood.undo_bill, bill_id, _who(x_app_token or token))
    return {"ok": True}


@app.get("/api/sunfood/bill/{bill_id}/{kind}.xlsx")
def api_sunfood_file(bill_id: int, kind: str, x_app_token: str = Header(default=""), token: str = Query(default="")):
    """His ใบวางบิล (kind=bill) or ใบเสร็จรับเงิน/ใบกำกับภาษี (kind=iv), as his own Excel sheet."""
    from urllib.parse import quote
    from app import sunfood
    _check_token(x_app_token, token)
    if kind not in ("bill", "iv"):
        raise HTTPException(404, "ไม่มีไฟล์นี้")
    body, name = _sf_call(sunfood.bill_file, bill_id, kind)
    return Response(content=body, media_type=XLSX, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


# ---------------------------------------------------- ใบกำกับภาษี แก่งคอย -- app/tax_invoices.py
def _ti_call(fn, *args):
    from app import tax_invoices
    if not supabase.configured():
        raise HTTPException(503, "ระบบยังไม่พร้อม")
    try:
        return fn(*args)
    except tax_invoices.TaxInvoiceError as exc:
        raise HTTPException(400, str(exc))
    except supabase.SupabaseError:
        logger.exception("tax invoices")
        raise HTTPException(502, "บันทึก / โหลดไม่สำเร็จ ลองใหม่อีกครั้ง")


@app.get("/api/tax-invoices/next")
def api_tax_invoices_next(code: str = Query(...), day: str = Query(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The number the next bill of this customer on this day gets (her running number)."""
    from app import tax_invoices
    _check_token(x_app_token, token)
    return _ti_call(tax_invoices.next_number_for, code, day)


@app.get("/api/tax-invoices/bills.xlsx")
def api_tax_invoices_bills(ids: str = Query(...), x_app_token: str = Header(default=""), token: str = Query(default="")):
    """These bills as her Excel file (one tab each, her own bill), to print."""
    from urllib.parse import quote
    from app import tax_invoices
    _check_token(x_app_token, token)
    body, name = _ti_call(tax_invoices.bills_file, [int(x) for x in ids.split(",") if x.strip().isdigit()])
    return Response(content=body, media_type=XLSX, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


@app.get("/api/tax-invoices/daily.xlsx")
def api_tax_invoices_daily(day: str = Query(...), x_app_token: str = Header(default=""), token: str = Query(default="")):
    """The day's summary for CP: one tab per CP place with its own bills and the numbers of the day that went elsewhere."""
    from urllib.parse import quote
    from app import tax_invoices
    _check_token(x_app_token, token)
    body, name = _ti_call(tax_invoices.daily_file, day)
    return Response(content=body, media_type=XLSX, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


@app.post("/api/tax-invoices/printed")
def api_tax_invoices_printed(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """พิมพ์แล้ว: tick or untick these bills."""
    from app import tax_invoices
    _check_token(x_app_token, token)
    return _ti_call(tax_invoices.set_printed, body.get("ids") or [], bool(body.get("printed", True)))


@app.get("/api/tax-invoices/deliveries")
def api_tax_deliveries(code: str = Query(...), month: str = Query(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """A monthly customer's deliveries: not yet on a ใบวางบิล, and on this month's."""
    from app import tax_invoices
    _check_token(x_app_token, token)
    return _ti_call(tax_invoices.deliveries, code, month)


@app.post("/api/tax-invoices/deliveries")
def api_tax_deliveries_add(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import tax_invoices
    _check_token(x_app_token, token)
    return _ti_call(tax_invoices.add_delivery, body, _who(x_app_token or token))


@app.put("/api/tax-invoices/deliveries/{row_id}")
def api_tax_deliveries_update(row_id: int, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import tax_invoices
    _check_token(x_app_token, token)
    return _ti_call(tax_invoices.update_delivery, row_id, body, _who(x_app_token or token))


@app.delete("/api/tax-invoices/deliveries/{row_id}")
def api_tax_deliveries_delete(row_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import tax_invoices
    _check_token(x_app_token, token)
    _ti_call(tax_invoices.delete_delivery, row_id, _who(x_app_token or token))
    return {"ok": True}


@app.post("/api/tax-invoices/monthly")
def api_tax_monthly(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The month's ใบวางบิล for a monthly customer: the next number, these deliveries on it."""
    from app import tax_invoices
    _check_token(x_app_token, token)
    return _ti_call(tax_invoices.make_monthly, body.get("code"), body.get("month"), body.get("delivery_ids") or [], _who(x_app_token or token))


@app.delete("/api/tax-invoices/monthly/{invoice_id}")
def api_tax_monthly_undo(invoice_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import tax_invoices
    _check_token(x_app_token, token)
    _ti_call(tax_invoices.undo_monthly, invoice_id, _who(x_app_token or token))
    return {"ok": True}


@app.get("/api/tax-invoices/monthly/{invoice_id}/file.xlsx")
def api_tax_monthly_file(invoice_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")):
    from urllib.parse import quote
    from app import tax_invoices
    _check_token(x_app_token, token)
    body, name = _ti_call(tax_invoices.monthly_file, invoice_id)
    return Response(content=body, media_type=XLSX, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


@app.get("/api/tax-invoices/monthly/{invoice_id}/lines")
def api_tax_monthly_lines(invoice_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The delivery lines on a ใบวางบิล (the list opens the row to show and edit them)."""
    from app import tax_invoices
    _check_token(x_app_token, token)
    return _ti_call(tax_invoices.monthly_lines, invoice_id)


@app.put("/api/tax-invoices/monthly/lines/{row_id}")
def api_tax_monthly_line_update(row_id: int, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """One line of a ใบวางบิล changed; the bill's sums follow and its พิมพ์แล้ว is cleared."""
    from app import tax_invoices
    _check_token(x_app_token, token)
    return _ti_call(tax_invoices.update_monthly_line, row_id, body, _who(x_app_token or token))


@app.delete("/api/tax-invoices/monthly/lines/{row_id}")
def api_tax_monthly_line_delete(row_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import tax_invoices
    _check_token(x_app_token, token)
    return _ti_call(tax_invoices.delete_monthly_line, row_id, _who(x_app_token or token))


@app.get("/api/tax-invoices/monthly/{invoice_id}/tax.xlsx")
def api_tax_monthly_tax_file(invoice_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")):
    """The one-line ใบเสร็จรับเงิน / ใบกำกับภาษี that goes with a ใบวางบิล (โรงหมู)."""
    from urllib.parse import quote
    from app import tax_invoices
    _check_token(x_app_token, token)
    body, name = _ti_call(tax_invoices.monthly_tax_file, invoice_id)
    return Response(content=body, media_type=XLSX, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


@app.get("/api/tax-invoices/cn")
def api_tax_cn(code: str = Query(...), month: str = Query(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """ใบลดหนี้ ศูนย์จำหน่าย: the month's bills with CP's weighed kg, the ใบลดหนี้ made or as it would be."""
    from app import tax_invoices
    _check_token(x_app_token, token)
    return _ti_call(tax_invoices.cn_view, code, month)


@app.post("/api/tax-invoices/cn")
def api_tax_cn_make(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Make the month's ใบลดหนี้ from the bills that weighed less than billed."""
    from app import tax_invoices
    _check_token(x_app_token, token)
    return _ti_call(tax_invoices.make_cn, body.get("code"), body.get("month"), body, _who(x_app_token or token))


@app.delete("/api/tax-invoices/cn/{cn_id}")
def api_tax_cn_undo(cn_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import tax_invoices
    _check_token(x_app_token, token)
    _ti_call(tax_invoices.undo_cn, cn_id, _who(x_app_token or token))
    return {"ok": True}


@app.get("/api/tax-invoices/cn/{cn_id}/file.xlsx")
def api_tax_cn_file(cn_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")):
    """The ใบลดหนี้ as an Excel file in the bookkeeper's own format, to print."""
    from urllib.parse import quote
    from app import tax_invoices
    _check_token(x_app_token, token)
    body, name = _ti_call(tax_invoices.cn_file, cn_id)
    return Response(content=body, media_type=XLSX, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


@app.put("/api/tax-invoices/{row_id}/weighed")
def api_tax_invoices_weighed(row_id: int, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """น้ำหนักจริง (CP's weigh-in) and เลขที่บิลส่งของ of one bill."""
    from app import tax_invoices
    _check_token(x_app_token, token)
    return _ti_call(tax_invoices.set_weighed, row_id, body, _who(x_app_token or token))


@app.get("/api/tax-invoices/log")
def api_tax_invoices_log(month: str = Query(...), to: str = Query(default=""), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Who changed, deleted, cancelled or made what on the ใบกำกับภาษี page, with the old values. The owner's alone."""
    from app import tax_invoices
    _check_owner(x_app_token, token)
    return _ti_call(tax_invoices.log_view, month, to or None)


@app.get("/api/tax-invoices")
def api_tax_invoices(month: str = Query(default=""), to: str = Query(default=""), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """A month of Kaeng Khoi's tax invoices: the rows, the summary by customer, the customers and their prices."""
    from app import mgr, tax_invoices
    _check_token(x_app_token, token)
    if not month:
        month = mgr.today_th().strftime("%Y-%m")           # this month: where today's invoices are typed
    return _ti_call(tax_invoices.view, month, to or None)


@app.post("/api/tax-invoices")
def api_tax_invoices_add(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import tax_invoices
    _check_token(x_app_token, token)
    return _ti_call(tax_invoices.add, body, _who(x_app_token or token))


@app.put("/api/tax-invoices/{row_id}")
def api_tax_invoices_update(row_id: int, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import tax_invoices
    _check_token(x_app_token, token)
    return _ti_call(tax_invoices.update, row_id, body, _who(x_app_token or token))


@app.delete("/api/tax-invoices/{row_id}")
def api_tax_invoices_delete(row_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import tax_invoices
    _check_token(x_app_token, token)
    _ti_call(tax_invoices.delete, row_id, _who(x_app_token or token))
    return {"ok": True}


@app.post("/api/tax-invoices-setup/customers")
def api_tax_invoice_customer(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import tax_invoices
    _check_token(x_app_token, token)
    return _ti_call(tax_invoices.save_customer, body)


@app.post("/api/tax-invoices-setup/prices")
def api_tax_invoice_price(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import tax_invoices
    _check_token(x_app_token, token)
    return _ti_call(tax_invoices.add_price, body, _who(x_app_token or token))


@app.delete("/api/tax-invoices-setup/prices/{price_id}")
def api_tax_invoice_price_delete(price_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import tax_invoices
    _check_token(x_app_token, token)
    _ti_call(tax_invoices.delete_price, price_id, _who(x_app_token or token))
    return {"ok": True}


# ---------------------------------------------------- ยอดขายรายวัน (คิดเงินเดือน) -- app/driver_days.py
def _dd_call(fn, *args):
    from app import driver_days
    if not supabase.configured():
        raise HTTPException(503, "ระบบยังไม่พร้อม")
    try:
        return fn(*args)
    except driver_days.DriverDaysError as exc:
        raise HTTPException(400, str(exc))
    except supabase.SupabaseError:
        logger.exception("driver days")
        raise HTTPException(502, "บันทึก / โหลดไม่สำเร็จ ลองใหม่อีกครั้ง")


@app.get("/api/driver-days")
def api_driver_days(month: str = Query(default=""), half: int = Query(default=0), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Every รถสาย driver and how many days of the month (or half-month) each has."""
    from app import driver_days, mgr
    _check_token(x_app_token, token)
    if not month:                                     # this company month, whole (half = 0); an old page may still ask for a half
        month = f"{mgr.today_th():%Y-%m}"           # the month being closed stays on until the calendar month ends (owner, 26 Nov 2026)
    return _dd_call(driver_days.overview, month, half)


@app.get("/api/driver-days/export.xlsx")
def api_driver_days_export(month: str = Query(...), half: int = Query(default=0), x_app_token: str = Header(default=""), token: str = Query(default="")):
    """ยอดขายรายวัน as Excel: a summary tab, then a tab per driver (half = 1 / 2, or 0 = the whole month)."""
    from urllib.parse import quote
    from app import driver_days
    _check_token(x_app_token, token)
    body, name = _dd_call(driver_days.export, month, half)
    return Response(content=body, media_type=XLSX, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


@app.get("/api/driver-days/{employee_id}")
def api_driver_days_sheet(employee_id: str, month: str = Query(...), half: int = Query(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import driver_days
    _check_token(x_app_token, token)
    return _dd_call(driver_days.sheet, employee_id, month, half)


@app.put("/api/driver-days/{employee_id}")
def api_driver_days_save(employee_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import driver_days
    _check_token(x_app_token, token)
    return _dd_call(driver_days.save, employee_id, body.get("month"), body.get("half"), body.get("rows") or [])


@app.put("/api/driver-days/{employee_id}/checked")
def api_driver_days_checked(employee_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """{day, ok}: a day the page flagged was checked against the paper and is right (ok false takes it back). No figure changes."""
    from app import driver_days
    _check_token(x_app_token, token)
    return _dd_call(driver_days.set_checked, employee_id, body.get("day"), body.get("ok") is True, _who(x_app_token or token))


# ---------------------------------------------------- คำนวณเงินเดือน: the checklist of inputs (26 Nov 2026) -- app/payroll.py
# Pay data rides on its own menu ("payroll") and its own prefix: nothing here is reachable through /api/employees, /api/loans ...
# The lock is the menu gate alone (owner's brief, 26 Nov 2026): this page does NOT ask for the old second lock of พนักงาน (HR_PIN /
# X-HR-Pin, see _hr_call). If HR_PIN is ever set on the server again and pay should sit behind it, call employees.check_pin here.
def _pw_call(fn, *args, **kwargs):
    import httpx
    from app import payroll
    if not supabase.configured():
        raise HTTPException(503, "ระบบยังไม่พร้อม")
    try:
        return fn(*args, **kwargs)
    except payroll.PayrollConflict as exc:                   # an export of figures that changed since the page was read
        raise HTTPException(409, str(exc))
    except payroll.PayrollError as exc:
        raise HTTPException(400, str(exc))
    except (supabase.SupabaseError, httpx.HTTPError):         # an error answer from the database, or none at all (timeout)
        logger.exception("payroll")
        raise HTTPException(502, "โหลดไม่สำเร็จ ลองใหม่อีกครั้ง")


@app.get("/api/payroll/checklist")
def api_payroll_checklist(month: str = Query(default=""), fresh: bool = Query(default=False), have: str = Query(default="", max_length=32),
                          x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """What the pay calculation of a pay month (26th - 25th) needs and what is already in: by kind of input and per person. Reads only.
    have = the stamp of the answer the page shows: the same answer comes back as {"same": true} (the read on every return to the tab)."""
    from app import mgr, payroll
    _check_token(x_app_token, token)
    out = _pw_call(payroll.load, month, mgr.today_th(), fresh=fresh)
    return payroll.same_as(out, have) or out


@app.patch("/api/payroll/rules/{employee_id}")
def api_payroll_rule_save(employee_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """One person's pay rule, fixed from the pay page's unfolded person (owner, 29 Nov 2026): the owner only. app/payroll_rules.py."""
    from app import mgr, payroll_rules
    _check_owner(x_app_token, token)
    return _pw_call(payroll_rules.save, employee_id, body, mgr.today_th())


@app.put("/api/payroll/truck-day/{employee_id}")
def api_payroll_truck_day(employee_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The timetable's เด็กรถ switch (owner, 29 Nov 2026): on / off / ถูกแล้ว on one day, or every automatic day of his is right, into the
    pay rule's own truck_days / truck_plant -- the owner only, exactly like PATCH /api/payroll/rules. app/attendance_truck.py."""
    from app import attendance_truck, mgr
    _check_owner(x_app_token, token)
    return _pw_call(attendance_truck.answer, employee_id, body, mgr.today_th())


@app.post("/api/payroll/export")
def api_payroll_export(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> Response:
    """One form of the pay month as the final Excel workbook in the v9 layout (form = drivers | workers -- สระบุรี's two -- | kk, แก่งคอย's
    one for everyone there; owner 29 Nov 2026: "one sheet only required"), the slips with the bank
    accounts, AND the record that it was exported (owner, 29 Nov 2026: "an export button with status telling me to clear undone items
    first"): the owner only -- the one place an account number leaves the database. {month, form, fingerprint}: only a form with
    nothing undone, and only the figures his page showed (payroll.export_status) -- else 409 {detail, export: the form's status now}.
    A month HQ worked out itself: a copy of HQ's figures, nothing recorded. A POST: the record is a write. app/payroll_export.py."""
    from urllib.parse import quote
    from app import mgr, payroll, payroll_export
    _check_owner(x_app_token, token)

    def run():
        try:
            return payroll_export.export(body.get("month"), body.get("form"), body.get("fingerprint"), _who(x_app_token or token), mgr.today_th())
        except payroll.PayrollConflict as exc:
            return exc

    got = _pw_call(run)
    if isinstance(got, payroll.PayrollConflict):
        return JSONResponse(status_code=409, content={"detail": str(got), "export": got.status}, headers={"Cache-Control": "no-store"})
    data, name, _status = got
    return Response(content=data, media_type=XLSX, headers={"Content-Disposition": f"attachment; filename=\"payroll.xlsx\"; filename*=UTF-8''{quote(name)}",
                                                            "Cache-Control": "no-store"})


@app.get("/api/payroll/bank")
def api_payroll_bank(month: str = Query(default=""), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """ไฟล์โอนธนาคาร: may the bank's transfer file of the month be made, and what stops it (names only, never an account number). The owner
    only. app/payroll_bank.py."""
    from app import mgr, payroll_bank
    _check_owner(x_app_token, token)
    return _pw_call(payroll_bank.look, month, mgr.today_th())


@app.get("/api/payroll/cash")
def api_payroll_cash(month: str = Query(default=""), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """สรุปเงินสด: the cash to have ready per branch, กลางเดือน and สิ้นเดือน (owner, 30 Dec 2026). The owner only. app/payroll_cash.py."""
    from app import mgr, payroll_cash
    _check_owner(x_app_token, token)
    return _pw_call(payroll_cash.look, month, mgr.today_th())


@app.post("/api/payroll/bank/template")
def api_payroll_bank_template(file: UploadFile = File(...), save: bool = Form(default=False), x_app_token: str = Header(default=""),
                              token: str = Query(default="")) -> dict:
    """The last file sent to the bank: what it holds that IceBox does not, by name; save = keep it (only accounts that are empty). The owner only."""
    from app import payroll_bank
    _check_owner(x_app_token, token)
    return _pw_call(payroll_bank.upload, file.file.read(payroll_bank.MAX_BYTES + 1), file.filename or "", save, _who(x_app_token or token))


@app.post("/api/payroll/bank/export")
def api_payroll_bank_export(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> Response:
    """The bank's transfer file of a pay month {month, date, fingerprint}: the owner only. Makes a file; sends no money."""
    from urllib.parse import quote
    from app import mgr, payroll_bank
    _check_owner(x_app_token, token)
    data, name = _pw_call(payroll_bank.export, body.get("month"), body.get("date"), body.get("fingerprint"), _who(x_app_token or token), mgr.today_th())
    return Response(content=data, media_type=payroll_bank.XLS, headers={"Content-Disposition": f"attachment; filename=\"bank.xls\"; filename*=UTF-8''{quote(name)}",
                                                                       "Cache-Control": "no-store"})


@app.get("/api/payables")
def api_payables(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Every shop: what it is owed, its bills (wherever they were recorded) and its payments."""
    from app import mgr, payables
    _check_token(x_app_token, token)
    return _pay_call(payables.load, mgr.today_th())


@app.post("/api/payables/payments")
def api_payables_pay(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """A payment to one shop (mum's cheque, a transfer, cash, or "paid before the app") and the bills it pays."""
    from app import mgr, payables
    _check_token(x_app_token, token)
    shop = str(body.get("shop") or "").strip()
    if not shop:
        raise HTTPException(400, "ไม่ระบุร้าน")
    return _pay_call(payables.add_payment, shop, body, _who(x_app_token or token), mgr.today_th())


@app.delete("/api/payables/payments/{payment_id}")
def api_payables_unpay(payment_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import payables
    _check_token(x_app_token, token)
    return _pay_call(payables.delete_payment, payment_id)


@app.post("/api/payables/pays-now")
def api_payables_pays_now(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """A shop paid in cash / by transfer on the day: its bills are never owed."""
    from app import payables
    _check_token(x_app_token, token)
    shop = str(body.get("shop") or "").strip()
    if not shop:
        raise HTTPException(400, "ไม่ระบุร้าน")
    return _pay_call(payables.set_pays_now, shop, bool(body.get("on")))


# --------------------------------------------------------------------------------------------- ใบอนุญาต · เอกสาร (12 Nov 2026; a person's own menu since 13 Nov)
def _lic_call(fn, *args, **kwargs):
    from app import licences
    if not supabase.configured():
        raise HTTPException(503, "ระบบยังไม่พร้อม")
    try:
        return fn(*args, **kwargs)
    except licences.LicenceError as exc:
        raise HTTPException(400, str(exc))
    except supabase.SupabaseError:
        logger.exception("licences")
        raise HTTPException(502, "บันทึก / โหลดไม่สำเร็จ ลองใหม่อีกครั้ง")


@app.get("/api/licences")
def api_licences(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import licences, mgr
    _check_token(x_app_token, token)
    out = _lic_call(licences.load, mgr.today_th())
    out["feed_path"] = f"/api/licences/calendar.ics?k={licences.feed_key(settings.app_token)}"
    return out


@app.post("/api/licences")
def api_licence_new(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import licences
    _check_token(x_app_token, token)
    return _lic_call(licences.create, body)


@app.patch("/api/licences/{doc_id}")
def api_licence_edit(doc_id: int, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import licences
    _check_token(x_app_token, token)
    return _lic_call(licences.update, doc_id, body)


@app.delete("/api/licences/{doc_id}")
def api_licence_remove(doc_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import licences
    _check_token(x_app_token, token)
    return _lic_call(licences.remove, doc_id)


@app.post("/api/licences/{doc_id}/files")
def api_licence_file(doc_id: int, file: UploadFile = File(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """A new copy (scan / photo / PDF): kept as the current one, the old one as history, and read for its dates."""
    from app import licences
    _check_token(x_app_token, token)
    data = file.file.read(licences.MAX_FILE + 1)
    return _lic_call(licences.add_file, doc_id, file.filename or "file", data, _who(x_app_token or token))


@app.get("/api/licences/files/{file_id}")
def api_licence_file_get(file_id: int, download: int = 0, x_app_token: str = Header(default=""), token: str = Query(default="")) -> Response:
    from urllib.parse import quote

    from app import licences
    _check_token(x_app_token, token)
    data, mime, name = _lic_call(licences.file_data, file_id)
    disp = "attachment" if download else "inline"
    return Response(content=data, media_type=mime, headers={"Content-Disposition": f"{disp}; filename=file; filename*=UTF-8''{quote(name)}",
                                                            "Cache-Control": "private, max-age=600"})


@app.get("/api/licences/employee/{employee_id}")
def api_licences_of(employee_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import licences, mgr
    _check_token(x_app_token, token)
    return {"docs": _lic_call(licences.for_employee, employee_id, mgr.today_th())}


@app.get("/api/licences/calendar.ics")
def api_licences_ics(k: str = Query(default="")) -> Response:
    """The owner's Google Calendar subscribes to this (a secret link, no sign-in): every expiry / due date and its reminder."""
    from app import licences
    if not settings.app_token or not hmac.compare_digest((k or "").encode(), licences.feed_key(settings.app_token).encode()):
        raise HTTPException(404, "ไม่พบ")
    from datetime import datetime, timezone
    body = _lic_call(licences.calendar_feed, datetime.now(timezone.utc))
    return Response(content=body, media_type="text/calendar; charset=utf-8", headers={"Cache-Control": "private, max-age=600"})


@app.get("/api/cash-fuel/summary.{kind}")
def api_cash_fuel_summary(kind: str, month: str, batch: int = 0, branch: str = "สระบุรี", x_app_token: str = Header(default=""),
                          token: str = Query(default="")) -> Response:
    """รายการค่าน้ำมัน for HQ: Excel, or PDF made from it."""
    from urllib.parse import quote

    from app import cash_fuel, route_docx
    _check_token(x_app_token, token)
    if kind not in ("xlsx", "pdf") or not re.fullmatch(r"\d{4}-\d{2}", month):
        raise HTTPException(404, "ไม่พบ")
    if kind == "pdf" and not route_docx.soffice():
        raise HTTPException(503, "เซิร์ฟเวอร์ยังไม่มีโปรแกรมทำ PDF — ดาวน์โหลดเป็น Excel")
    data, mime, name = _fuel_call(lambda: cash_fuel.summary_file(cash_fuel.check_branch(branch), month, batch or None, kind))
    disp = "inline" if kind == "pdf" else "attachment"
    return Response(content=data, media_type=mime, headers={"Content-Disposition": f"{disp}; filename=fuel.{kind}; filename*=UTF-8''{quote(name)}"})


@app.post("/api/d/reopen-request")
def api_driver_reopen_request(body: dict = Body(...), x_driver_token: str = Header(default="")) -> dict:
    from app import route_sales
    driver = _route_call(route_sales.driver_for_token, x_driver_token)
    return _route_call(route_sales.request_reopen, driver, str(body.get("day") or ""))


@app.post("/api/d/test-reset")
def api_driver_test_reset(x_driver_token: str = Header(default="")) -> dict:
    """The test route only: wipe its days to try again (owner, 19 Nov 2026)."""
    from app import route_sales
    driver = _route_call(route_sales.driver_for_token, x_driver_token)
    return _route_call(route_sales.reset_test_route, driver)


@app.post("/api/d/logout")
def api_driver_logout(x_driver_token: str = Header(default="")) -> dict:
    from app import route_sales
    _route_call(route_sales.logout, x_driver_token)
    return {"ok": True}


@app.get("/api/sales-routes")
def api_sales_routes(branch: str = "สระบุรี", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import route_sales
    _check_token(x_app_token, token)
    return {"routes": _route_call(route_sales.routes_overview, branch), "today": route_sales.today().isoformat()}


# ---- ร้านสาขา: every 7-11 / Big C / Lotus's / CJ branch on the sheets, and the 7-11s CP ALL says are about to open (app/chain_stores.py).
# Under /api/sales-routes so whoever has the ใบขายรถสาย menu (the bookkeeper) uses it; declared before the {route_id} paths.
MAX_CHAIN_MAIL_BYTES = 25 * 1024 * 1024


def _chain_call(fn, *args, **kwargs):
    from app import chain_stores
    if not supabase.configured():
        raise HTTPException(503, "ระบบยังไม่พร้อม")
    try:
        return fn(*args, **kwargs)
    except chain_stores.ChainError as exc:
        raise HTTPException(422, str(exc))
    except supabase.SupabaseError:
        logger.exception("chain stores call failed")
        raise HTTPException(502, "ระบบขัดข้อง ลองใหม่อีกครั้ง")


@app.get("/api/sales-routes/chain-stores")
def api_chain_stores(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import chain_stores
    _check_token(x_app_token, token)
    supplied = x_app_token or token
    out = _chain_call(chain_stores.overview)
    out["owner"] = _chain_owner(supplied)
    return out


@app.post("/api/sales-routes/chain-stores/upload")
def api_chain_stores_upload(files: list[UploadFile] = File(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """CP's Excel files dropped on the page (the mail did not reach IceBox, or the first load): read exactly as a mail's are."""
    from app import chain_stores
    _check_token(x_app_token, token)
    if len(files) > chain_stores.MAX_FILES:
        raise HTTPException(413, f"ส่งได้ครั้งละไม่เกิน {chain_stores.MAX_FILES} ไฟล์")
    got = []
    for f in files:
        data = f.file.read(chain_stores.MAX_FILE_BYTES + 1)
        got.append((f.filename or "upload", None if len(data) > chain_stores.MAX_FILE_BYTES else data))
    return _chain_call(chain_stores.ingest, got, source="upload", who=_who(x_app_token or token))


@app.get("/api/sales-routes/chain-stores/check")
def api_chain_stores_check(chain: str, code: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import chain_stores
    _check_token(x_app_token, token)
    return _chain_call(chain_stores.check_code, chain, code)


@app.post("/api/sales-routes/chain-stores/assign")
def api_chain_stores_assign(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """เพิ่มเข้าใบงาน: a waiting branch onto a รถสาย's sheet."""
    from app import chain_stores
    _check_token(x_app_token, token)
    try:
        store_id, route_id = int(body.get("store_id")), int(body.get("route_id"))
    except (TypeError, ValueError):
        raise HTTPException(422, "เลือกรถสาย")
    return _chain_call(chain_stores.assign, store_id, route_id, _who(x_app_token or token), seq=body.get("seq"), name=body.get("name"), pack=body.get("pack"))


@app.post("/api/sales-routes/chain-stores/add")
def api_chain_stores_add(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """A branch typed by the office: onto a sheet (route_id) or into the pool (none)."""
    from app import chain_stores
    _check_token(x_app_token, token)
    return _chain_call(chain_stores.add_store, str(body.get("chain") or ""), str(body.get("code") or ""), str(body.get("name") or ""),
                       _who(x_app_token or token), route_id=body.get("route_id") or None, seq=body.get("seq"),
                       open_date=body.get("open_date") or None, sheet=body.get("sheet_name") or None, pack=body.get("pack"))


@app.post("/api/sales-routes/chain-stores/drop")
def api_chain_stores_drop(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import chain_stores
    _check_token(x_app_token, token)
    return _chain_call(chain_stores.drop, int(body.get("store_id") or 0), _who(x_app_token or token))


@app.post("/api/sales-routes/chain-stores/ack")
def api_chain_stores_ack(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import chain_stores
    _check_token(x_app_token, token)
    ids = [int(i) for i in (body.get("notice_ids") or []) if str(i).isdigit()][:200]
    return _chain_call(chain_stores.ack, ids, _who(x_app_token or token))


@app.post("/api/sales-routes/chain-stores/dismiss")
def api_chain_stores_dismiss(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import chain_stores
    _check_token(x_app_token, token)
    return _chain_call(chain_stores.dismiss, int(body.get("store_id") or 0), bool(body.get("on", True)), _who(x_app_token or token), note=body.get("note"))


@app.post("/api/sales-routes/chain-stores/mail-key")
def api_chain_stores_mail_key(request: Request, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The owner's: a new key for the Gmail script (the old one stops), and the script with the key in it. Shown once."""
    from app import chain_stores
    _check_owner(x_app_token, token)
    host = request.headers.get("x-forwarded-host") or request.url.netloc
    scheme = "http" if host.split(":")[0] in ("localhost", "127.0.0.1", "testserver") else "https"
    key = _chain_call(chain_stores.new_mail_key, _who(x_app_token or token))["key"]
    return {"key": key, "script": chain_stores.apps_script(f"{scheme}://{host}", key)}


@app.get("/api/sales-routes/chain-stores/{store_id}/history")
def api_chain_store_history(store_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import chain_stores
    _check_token(x_app_token, token)
    return _chain_call(chain_stores.history, store_id)


@app.get("/api/sales-routes/chain-stores/{store_id}/map")
def api_chain_store_map(store_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> Response:
    from app import chain_stores
    _check_token(x_app_token, token)
    data, kind = _chain_call(chain_stores.map_image, store_id)
    return Response(content=data, media_type=kind, headers={"Cache-Control": "private, max-age=3600"})


def _chain_owner(supplied: str) -> bool:
    return _is_owner(supplied) or (supplied.startswith("u_") and users.is_owner_user(users.session_user(supplied)))


@app.get("/api/sales-routes/chain-stores/{store_id}/place")
def api_chain_store_place(store_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Where a branch is, as numbers (owner, 24 Dec 2026: "have a google maps link and latitude long should be formatted"): for the
    map popup. `owner` says whether the page may ask for the trucks that pass closest and set the point."""
    from app import chain_stores
    _check_token(x_app_token, token)
    out = _chain_call(chain_stores.place, store_id)
    out["owner"] = _chain_owner(x_app_token or token)
    return out


@app.post("/api/sales-routes/chain-stores/{store_id}/place")
def api_chain_store_set_place(store_id: int, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The owner's: the point an AI read off CP's picture is right ({"confirm": true}), or the point is here ({"point": coordinates
    or a Google Maps link}). Nothing an AI read is confirmed by anyone else."""
    from app import chain_stores
    _check_owner(x_app_token, token)
    out = _chain_call(chain_stores.set_place, store_id, body, _who(x_app_token or token))
    out["owner"] = True
    return out


@app.get("/api/sales-routes/chain-stores/{store_id}/near")
def api_chain_store_near(store_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The trucks whose stored routes pass closest to the branch, with the รถสาย each drives. The owner's alone, as everything read
    from the trucks' GPS is (/api/gps/near)."""
    from app import chain_stores
    _check_owner(x_app_token, token)
    return _chain_call(chain_stores.near, store_id)


@app.post("/api/chain-mail/in")
async def api_chain_mail_in(request: Request) -> dict:
    """The owner's Gmail script posts CP's attachments here. No sign-in: the key in the body is the pass (made on the page, only
    its hash kept). The answer says nothing about our stores."""
    from app import chain_stores
    if int(request.headers.get("content-length") or 0) > MAX_CHAIN_MAIL_BYTES:
        raise HTTPException(413, "too large")
    raw = b""
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > MAX_CHAIN_MAIL_BYTES:
            raise HTTPException(413, "too large")
    try:
        body = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "bad json")
    if not isinstance(body, dict) or not supabase.configured():
        raise HTTPException(400 if supabase.configured() else 503, "bad request")
    try:
        out = await run_in_threadpool(chain_stores.mail_in, body)
    except chain_stores.BadKey:
        raise HTTPException(403, "bad key")
    except supabase.SupabaseError:
        raise HTTPException(502, "try again")
    return {"ok": True, "read": sum(1 for f in out["files"] if f["result"] == "read")}


@app.post("/api/sales-routes/{route_id}/pin")
def api_sales_route_pin(route_id: int, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import route_sales
    _check_token(x_app_token, token)
    return _route_call(route_sales.set_pin, route_id, str(body.get("pin") or ""))


@app.post("/api/sales-routes/{route_id}/signout")
def api_sales_route_signout(route_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import route_sales
    _check_token(x_app_token, token)
    return {"signed_out": _route_call(route_sales.sign_out_phones, route_id)}


@app.get("/api/sales-routes/{route_id}/days")
def api_sales_route_days(route_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import route_sales
    _check_token(x_app_token, token)
    return _route_call(route_sales.route_days, route_id)


@app.get("/api/sales-routes/day/{day_id}")
def api_sales_route_day(day_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import route_sales
    _check_token(x_app_token, token)
    return _route_call(route_sales.day_detail, day_id)


@app.post("/api/sales-routes/day/{day_id}/reopen")
def api_sales_route_reopen(day_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import route_sales
    _check_token(x_app_token, token)
    return _route_call(route_sales.reopen_day, day_id)


@app.post("/api/sales-routes/day/{day_id}/returns")
def api_sales_route_returns(day_id: int, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import route_sales
    _check_token(x_app_token, token)
    return _route_call(route_sales.set_returns, day_id, body.get("returns") or {})


def _sheet_day(day: str):
    from datetime import date as _date
    if not day:
        return None
    try:
        return _date.fromisoformat(day)
    except ValueError:
        raise HTTPException(400, "วันที่ไม่ถูกต้อง")


# ใบงานคนขับ as Excel only (owner, 6 Dec 2026: "remove word and pdf exports"; app/route_docx.py stays: its soffice() makes other PDFs)
@app.get("/api/sales-routes/all/sheet.{kind}")
def api_sales_routes_all_sheets(kind: str, day: str = "", branch: str = "สระบุรี", x_app_token: str = Header(default=""),
                                token: str = Query(default="")) -> Response:
    """Every route's ใบงานคนขับ in one Excel file, one tab per route (blank, or one day)."""
    from urllib.parse import quote

    from app import route_sales, route_sheet
    _check_token(x_app_token, token)
    if kind != "xlsx":
        raise HTTPException(404, "ไม่พบ")
    d = _sheet_day(day)
    routes = [r for r in _route_call(route_sales.routes_overview, branch) if r.get("active", True)]
    sheets = [_route_call(route_sheet.load, r["id"], d) for r in routes]
    name = f"ใบงานคนขับ ทุกสาย {route_sheet.be_date(d.isoformat()).replace('/', '-') if d else 'ใบเปล่า'}"
    return Response(content=route_sheet.to_xlsx_many(sheets), media_type=XLSX,
                    headers={"Content-Disposition": f"attachment; filename=sheet.xlsx; filename*=UTF-8''{quote(name + '.xlsx')}"})


@app.get("/api/sales-routes/{route_id}/sheet")
def api_sales_route_sheet(route_id: int, day: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """ใบงานคนขับ for the print view (PDF from the browser): one day filled in, or blank without a day."""
    from app import route_sheet
    _check_token(x_app_token, token)
    return _route_call(route_sheet.load, route_id, _sheet_day(day))


@app.get("/api/sales-routes/{route_id}/sheet.xlsx")
def api_sales_route_sheet_xlsx(route_id: int, day: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")) -> Response:
    from app import route_sheet
    _check_token(x_app_token, token)
    s = _route_call(route_sheet.load, route_id, _sheet_day(day))
    name = f"ใบงานคนขับ รถ{s['truck_no']} {route_sheet.be_date(s['day']).replace('/', '-') or 'ใบเปล่า'}.xlsx"
    from urllib.parse import quote
    return Response(content=route_sheet.to_xlsx(s), media_type=XLSX,
                    headers={"Content-Disposition": f"attachment; filename=sheet.xlsx; filename*=UTF-8''{quote(name)}"})


# --------------------------------------------------------------------------------------------- ทะเบียนลูกค้า (app/customers.py)
def _cust_call(fn, *args, **kwargs):
    from app import customers
    if not supabase.configured():
        raise HTTPException(503, "ระบบยังไม่พร้อม")
    try:
        return fn(*args, **kwargs)
    except customers.CustomerError as exc:
        raise HTTPException(400, str(exc))
    except supabase.SupabaseError:
        logger.exception("customers")
        raise HTTPException(502, "โหลด / บันทึกไม่สำเร็จ ลองใหม่อีกครั้ง")


@app.get("/api/customers")
def api_customers(branch: str = "สระบุรี", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import customers
    _check_token(x_app_token, token)
    return _cust_call(customers.list_register, branch)


@app.get("/api/customers/route/{truck_no}")
def api_customers_route(truck_no: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import customers
    _check_token(x_app_token, token)
    return {"customers": _cust_call(customers.route_customers, truck_no)}


@app.get("/api/customers/photo/{photo_id}")
def api_customers_photo(photo_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> Response:
    """An ID card / form photo from the private bucket: never cached by a shared cache."""
    from app import customers
    _check_token(x_app_token, token)
    data, mime = _cust_call(customers.photo, photo_id)
    return Response(content=data, media_type=mime, headers={"Cache-Control": "private, no-store"})


@app.get("/api/customers/for/{customer_id}")
def api_customer_for(customer_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """A route customer's own details (contact, ID card, GPS) and photos -- the customer form."""
    from app import customers
    _check_token(x_app_token, token)
    return _cust_call(customers.register_for_customer, customer_id)


@app.put("/api/customers/for/{customer_id}")
def api_customer_for_save(customer_id: int, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import customers
    _check_token(x_app_token, token)
    return _cust_call(customers.save_contact, customer_id, body)


@app.post("/api/customers/for/{customer_id}/photos")
def api_customer_for_photos(customer_id: int, files: list[UploadFile] = File(...), x_app_token: str = Header(default=""),
                            token: str = Query(default="")) -> dict:
    from app import customers
    _check_token(x_app_token, token)
    return _cust_call(customers.add_photos, customer_id, _read_uploads(files, 10))


@app.delete("/api/customers/photo/{photo_id}")
def api_customer_photo_delete(photo_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import customers
    _check_token(x_app_token, token)
    return _cust_call(customers.delete_photo, photo_id)


@app.get("/api/customers/{cust_no}")
def api_customer(cust_no: int, branch: str = "สระบุรี", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import customers
    _check_token(x_app_token, token)
    return _cust_call(customers.detail, branch, cust_no)


@app.post("/api/customers/{cust_no}/link")
def api_customer_link(cust_no: int, body: dict = Body(...), branch: str = "สระบุรี", x_app_token: str = Header(default=""),
                      token: str = Query(default="")) -> dict:
    from app import customers
    _check_token(x_app_token, token)
    cid = body.get("customer_id")
    return _cust_call(customers.link, branch, cust_no, int(cid) if cid else None)


def _who(supplied: str) -> str:
    """Who is doing this, for the logs: the access code is the owner; a sign-in is that person's name."""
    return "เจ้าของ" if _is_owner(supplied) else ((users.session_user(supplied) or {}).get("name") or "office")


@app.get("/api/sales-routes/{route_id}/office-day")
def api_sales_route_office_day(route_id: int, day: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The office day page: one route, one day (today without a day)."""
    from app import route_sales
    _check_token(x_app_token, token)
    return _route_call(route_sales.office_day, route_id, _sheet_day(day) or route_sales.today())


@app.put("/api/sales-routes/{route_id}/office-day")
def api_sales_route_office_save(route_id: int, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The owner / bookkeeper saves a day straight away (no reopen request)."""
    from app import route_sales
    _check_token(x_app_token, token)
    day = _sheet_day(str(body.get("day") or ""))
    if not day:
        raise HTTPException(400, "วันที่ไม่ถูกต้อง")
    who = _who(x_app_token or token)
    return _route_call(route_sales.office_save_day, route_id, day, body.get("doc") or {}, body.get("returns"), who)


@app.get("/api/sales-routes/bins/find")
def api_sales_routes_bin_find(q: str = "", branch: str = "สระบุรี", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """Where is this bin, and where has it been?"""
    from app import bins
    _check_token(x_app_token, token)
    found = bins.find(branch, q)
    for b in found:
        b["history"] = bins.history(b["id"])
    return {"bins": found}


@app.post("/api/sales-routes/bins/{bin_id}/return")
def api_sales_routes_bin_return(bin_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """เก็บคืน: the bin is back at the plant (kept in its history)."""
    from app import bins
    _check_token(x_app_token, token)
    try:
        return bins.return_bin(bin_id, _who(x_app_token or token) or "office")
    except bins.BinError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/sales-routes/{route_id}/customers")
def api_sales_route_add_customer(route_id: int, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import route_sales
    _check_token(x_app_token, token)
    return _route_call(route_sales.add_customer, route_id, {**body, "_who": _who(x_app_token or token)})


@app.patch("/api/sales-routes/customers/{customer_id}")
def api_sales_route_edit_customer(customer_id: int, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import route_sales
    _check_token(x_app_token, token)
    return _route_call(route_sales.update_customer, customer_id, {**body, "_who": _who(x_app_token or token)})


@app.post("/api/sales-routes/day/{day_id}/walkin")
def api_sales_route_walkin(day_id: int, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """A shop the driver added (เพิ่มลูกค้าเอง) becomes a customer on the route."""
    from app import route_sales
    _check_token(x_app_token, token)
    return _route_call(route_sales.walkin_to_customer, day_id, str(body.get("key") or ""))


@app.get("/api/sales-routes-attention")
def api_sales_routes_attention(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import route_sales
    _check_token(x_app_token, token)
    return _route_call(route_sales.attention)


@app.post("/api/sales-routes/day/{day_id}/close")
def api_sales_route_office_close(day_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The office sends a day the driver could not (route_sales.office_close_day)."""
    from app import route_sales
    _check_token(x_app_token, token)
    return _route_call(route_sales.office_close_day, day_id, _who(x_app_token or token))


@app.post("/api/sales-routes/day/{day_id}/check")
def api_sales_route_check(day_id: int, body: dict = Body(default={}), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import route_sales
    _check_token(x_app_token, token)
    return _route_call(route_sales.check_day, day_id, bool(body.get("checked", True)))


# --------------------------------------------------------------------------------------------- LINE group chat, recorded (app/line_log.py)
# The NongTick channel's webhook (owner, 1 Dec 2026): every event is stored, nothing is ever sent back. LINE's own signature is the only
# check (no app token: LINE cannot send one); the small log is the owner's only.
@app.post("/api/line/webhook")
async def api_line_webhook(request: Request, background: BackgroundTasks,
                           x_line_signature: str = Header(default="", alias="X-Line-Signature")) -> dict:
    from app import line_log
    body = await request.body()
    if not line_log.signature_ok(body, x_line_signature):
        raise HTTPException(400, "invalid signature")
    try:
        events = (json.loads(body or b"{}") or {}).get("events") or []
    except ValueError:
        events = []
    if events:
        background.add_task(line_log.record, events)
    return {"status": "ok"}


@app.get("/api/line/log")
def api_line_log(limit: int = 100, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import line_log
    _check_owner(x_app_token, token)
    return line_log.recent(limit)


# the group's photos / videos older than 7 days are cleaned up once a day (app/line_media.py, owner 18 Dec 2026). Owner only.
@app.get("/api/line/media-cleanup")
def api_line_media_cleanup(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import line_media
    _check_owner(x_app_token, token)
    return line_media.view()


@app.put("/api/line/media-cleanup")
def api_line_media_cleanup_set(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import line_media
    _check_owner(x_app_token, token)
    try:
        if "long_groups" in body:              # the groups whose files are kept a month (owner 26 Dec 2026: the fuel station's bill photos)
            return line_media.set_long_groups(body["long_groups"])
        if not isinstance(body.get("on"), bool):
            raise HTTPException(400, "on ต้องเป็น true / false")
        return line_media.set_on(body["on"])
    except line_media.InvalidGroups as exc:
        raise HTTPException(400, str(exc))
    except supabase.SupabaseError as exc:
        raise HTTPException(503, str(exc))


@app.post("/api/line/media-cleanup/run")
def api_line_media_cleanup_run(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import line_media
    _check_owner(x_app_token, token)
    if not line_media.ready():
        raise HTTPException(503, line_media.NEEDS_V127)
    return {"started": line_media.start()}


# who is who in the group (app/line_shift.py, owner 3 Dec 2026): a LINE poster -> an employee, so the timetable can read his shift from
# when he posts. Owner only; the list shows the posters nobody has named yet.
@app.get("/api/line/people")
def api_line_people(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import line_shift
    _check_owner(x_app_token, token)
    return line_shift.list_people()


@app.put("/api/line/people")
def api_line_person(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import line_shift
    _check_owner(x_app_token, token)
    try:
        return line_shift.set_person(body)
    except line_shift.InvalidLinePerson as exc:
        raise HTTPException(400, str(exc))


# --------------------------------------------------------------------------------------------- แชทลูกค้า: the วารีเทพ LINE OA (app/line_oa.py)
# A separate LINE channel from the NongTick group recorder above (owner, 17 Dec 2026): customers who write to the company's Official
# Account are answered from the owner's answer list, and the rest waits for him on the page. LINE's signature gates the webhook; every
# other endpoint is the owner's alone (no MENUS entry).
@app.post("/api/line-oa/webhook")
async def api_line_oa_webhook(request: Request, background: BackgroundTasks,
                              x_line_signature: str = Header(default="", alias="X-Line-Signature")) -> dict:
    from app import line_oa
    body = await request.body()
    if not line_oa.signature_ok(body, x_line_signature):
        raise HTTPException(400, "invalid signature")
    try:
        events = (json.loads(body or b"{}") or {}).get("events") or []
    except ValueError:
        events = []
    if events:
        background.add_task(line_oa.handle, events)
    return {"status": "ok"}


def _oa_call(fn, *args, **kwargs):
    from app import line_oa
    try:
        return fn(*args, **kwargs)
    except line_oa.OAError as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/oa")
def api_oa(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import line_oa
    _check_owner(x_app_token, token)
    return line_oa.overview()


@app.get("/api/oa/chat/{user_id}")
def api_oa_chat(user_id: str, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import line_oa
    _check_owner(x_app_token, token)
    return _oa_call(line_oa.chat, user_id)


@app.post("/api/oa/chat/{user_id}/send")
def api_oa_send(user_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import line_oa
    _check_owner(x_app_token, token)
    return _oa_call(line_oa.send_to, user_id, body.get("text"))


@app.put("/api/oa/chat/{user_id}/bot")
def api_oa_customer_bot(user_id: str, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import line_oa
    _check_owner(x_app_token, token)
    return _oa_call(line_oa.set_bot, bool(body.get("on")), user_id)


@app.put("/api/oa/bot")
def api_oa_bot(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import line_oa
    _check_owner(x_app_token, token)
    return _oa_call(line_oa.set_bot, bool(body.get("on")))


@app.post("/api/oa/asks/{ask_id}/answer")
def api_oa_answer(ask_id: int, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import line_oa
    _check_owner(x_app_token, token)
    return _oa_call(line_oa.answer_ask, ask_id, body)


@app.post("/api/oa/asks/{ask_id}/dismiss")
def api_oa_dismiss(ask_id: int, x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import line_oa
    _check_owner(x_app_token, token)
    return _oa_call(line_oa.dismiss_ask, ask_id)


@app.post("/api/oa/kb")
def api_oa_kb_add(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import line_oa
    _check_owner(x_app_token, token)
    return _oa_call(line_oa.save_kb, body)


@app.put("/api/oa/kb/{kb_id}")
def api_oa_kb_edit(kb_id: int, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import line_oa
    _check_owner(x_app_token, token)
    return _oa_call(line_oa.save_kb, body, kb_id)


@app.post("/api/oa/notify/code")
def api_oa_link_code(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import line_oa
    _check_owner(x_app_token, token)
    return line_oa.link_code()


@app.delete("/api/oa/notify")
def api_oa_unlink(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import line_oa
    _check_owner(x_app_token, token)
    return line_oa.unlink()


# --------------------------------------------------------------------------------------------- ทำความสะอาดหน้าโรง (app/foh_clean.py)
# The FOH cleaning record from the shift-leader group's captions (owner, 14 Dec 2026): the owner's alone -- no MENUS entry, every endpoint
# _check_owner, so staff never see it. Nothing here sends anything to LINE.
def _foh_call(fn, *args, **kwargs):
    from app import foh_clean
    if not supabase.configured():
        raise HTTPException(503, "ระบบยังไม่พร้อม")
    try:
        return fn(*args, **kwargs)
    except foh_clean.FohCleanError as exc:
        raise HTTPException(400, str(exc))
    except foh_clean.NotFound as exc:
        raise HTTPException(404, str(exc) or "ไม่พบ")
    except supabase.SupabaseError:
        logger.exception("foh clean")
        raise HTTPException(502, "บันทึก / โหลดไม่สำเร็จ ลองใหม่อีกครั้ง")


def _foh_month(m: str) -> str:
    from app import foh_clean
    return m or foh_clean.working_day(foh_clean.now_bkk()).strftime("%Y-%m")


@app.get("/api/foh-clean/month")
def api_foh_clean_month(m: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The month grid (ตาราง)."""
    from app import foh_clean
    _check_owner(x_app_token, token)
    return _foh_call(foh_clean.month_view, _foh_month(m))


@app.get("/api/foh-clean/queue")
def api_foh_clean_queue(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """รอตรวจ: the waiting records with their photos, the flagged ones, the counts, the items and the employees to pick from."""
    from app import foh_clean
    _check_owner(x_app_token, token)
    return _foh_call(foh_clean.queue)


@app.get("/api/foh-clean/cell")
def api_foh_clean_cell(task: str, day: str, area: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """One cell of the grid: its records, the note on a missed cell, a weekly point's last 5 days done."""
    from app import foh_clean
    _check_owner(x_app_token, token)
    return _foh_call(foh_clean.cell_view, task, area, day)


@app.get("/api/foh-clean/day-photos")
def api_foh_clean_day_photos(day: str, poster: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The photos of a working day for the manual picker, the poster's first."""
    from app import foh_clean
    _check_owner(x_app_token, token)
    return _foh_call(foh_clean.day_photos_view, day, poster)


@app.post("/api/foh-clean/records/bulk")
def api_foh_clean_bulk(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """ยืนยันที่เลือก: {"ids": [...]}."""
    from app import foh_clean
    _check_owner(x_app_token, token)
    return _foh_call(foh_clean.bulk_confirm, body.get("ids") or [], _who(x_app_token or token))


@app.post("/api/foh-clean/records/{rec_id}")
def api_foh_clean_record(rec_id: int, body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """{"action": confirm | reject | reopen | dismiss | edit | attach | detach | note | ack | void, ...}."""
    from app import foh_clean
    _check_owner(x_app_token, token)
    return _foh_call(foh_clean.decide, rec_id, str(body.get("action") or ""), body, _who(x_app_token or token))


@app.post("/api/foh-clean/manual")
def api_foh_clean_manual(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """เจ้าของติ๊กเอง (a note is required)."""
    from app import foh_clean
    _check_owner(x_app_token, token)
    return _foh_call(foh_clean.manual_tick, body, _who(x_app_token or token))


@app.put("/api/foh-clean/miss")
def api_foh_clean_miss(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The cause / fix of a missed cell, and ไม่ต้องทำวันนี้."""
    from app import foh_clean
    _check_owner(x_app_token, token)
    return _foh_call(foh_clean.set_miss, body, _who(x_app_token or token))


@app.get("/api/foh-clean/tasks")
def api_foh_clean_tasks(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import foh_clean
    _check_owner(x_app_token, token)
    return _foh_call(foh_clean.tasks_view)


@app.put("/api/foh-clean/tasks")
def api_foh_clean_task_status(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """An item's status from a date (today or later)."""
    from app import foh_clean
    _check_owner(x_app_token, token)
    return _foh_call(foh_clean.set_status, body, _who(x_app_token or token))


@app.get("/api/foh-clean/settings")
def api_foh_clean_settings(x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    from app import foh_clean
    _check_owner(x_app_token, token)
    return _foh_call(foh_clean.settings_view)


@app.put("/api/foh-clean/settings")
def api_foh_clean_settings_put(body: dict = Body(...), x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """เริ่มนับ only; the group is read-only."""
    from app import foh_clean
    _check_owner(x_app_token, token)
    return _foh_call(foh_clean.set_settings, body, _who(x_app_token or token))


_BYTE_RANGE = re.compile(r"bytes=(\d*)-(\d*)")


def _ranged(data: bytes, mime: str, range_header: str, headers: dict) -> Response:
    """The body, or the one byte range asked for (206 + Content-Range): Safari plays a <video> only from a server that answers ranges.
    A range past the end = 416; several ranges or a malformed one = the whole body (200)."""
    headers = {**headers, "Accept-Ranges": "bytes"}
    size = len(data)
    m = _BYTE_RANGE.fullmatch((range_header or "").strip())
    if not m or not (m.group(1) or m.group(2)):
        return Response(content=data, media_type=mime, headers=headers)
    if m.group(1):
        start, end = int(m.group(1)), min(int(m.group(2)) if m.group(2) else size - 1, size - 1)
    else:
        start, end = max(size - int(m.group(2)), 0), size - 1
    if start >= size or start > end:
        return Response(status_code=416, headers={**headers, "Content-Range": f"bytes */{size}"})
    return Response(content=data[start:end + 1], status_code=206, media_type=mime, headers={**headers, "Content-Range": f"bytes {start}-{end}/{size}"})


@app.get("/api/foh-clean/photo/{line_row_id}")
def api_foh_clean_photo(line_row_id: int, thumb: int = 0, x_app_token: str = Header(default=""), token: str = Query(default=""),
                        byte_range: str = Header(default="", alias="Range")):
    """A photo / video attached to a cleaning record (thumb=1: the small picture). 404 "ไฟล์ยังไม่มา" until LINE's file arrives. A
    Range header is honoured (the <video> on an iPhone / iPad / Mac asks by ranges)."""
    from app import foh_clean
    _check_owner(x_app_token, token)
    data, mime = _foh_call(foh_clean.photo, line_row_id, bool(thumb))
    return _ranged(data, mime, byte_range, {"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"})


@app.get("/api/foh-clean/print.xlsx")
def api_foh_clean_print(m: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")):
    """The A4 sheet for สาธารณสุข / อย. (only confirmed records count; ฉบับร่าง while any record of the month waits)."""
    from app import foh_clean_print
    _check_owner(x_app_token, token)
    body, name = _foh_call(foh_clean_print.print_month, _foh_month(m))
    return Response(content=body, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "private, no-store"})


@app.post("/api/foh-clean/rescan")
def api_foh_clean_rescan(since: str = "", x_app_token: str = Header(default=""), token: str = Query(default="")) -> dict:
    """The backfill (since=2026-12-01) or a re-read, in the background: {"started": true} at once, or "กำลังทำอยู่"."""
    from app import foh_clean
    _check_owner(x_app_token, token)
    return _foh_call(foh_clean.rescan, since or None)
