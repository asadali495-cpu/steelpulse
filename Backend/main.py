from collections import defaultdict, deque
import hashlib
import hmac
import io
import os
import re
import sqlite3
import time
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
import pandas as pd

from analytics import (
    build_dashboard_payload,
    clear_user_db,
    create_user_workbook,
    delete_user_entry,
    delete_user_workbook,
    export_dataframe_to_xlsx_bytes,
    init_user_db,
    list_user_workbooks,
    load_user_dataframe_from_db,
    save_user_dataframe_to_db,
    train_and_evaluate_reference_model,
    update_user_entry,
)

DB_TARGET = os.getenv("DATABASE_URL") or "steel_ledger.db"
EXCEL_PATH = "dynamic_steel.xlsx"

OWNER_USERNAME = os.getenv("OWNER_USERNAME", "admin")
OWNER_PASSWORD = os.getenv("OWNER_PASSWORD", "")
AUTH_SECRET = os.getenv("AUTH_SECRET", "")
TOKEN_TTL_SECONDS = 60 * 60 * 24 * 7  # 7 days

ROLE_OWNER = "owner"
ROLE_USER = "user"
ROLE_VIEWER = "viewer"

MAX_UPLOAD_BYTES = 4 * 1024 * 1024
MAX_UPLOAD_ROWS = 20_000
UPLOAD_KNOWN_COLUMNS = {
    "Date", "Weigh Bridge", "Category", "Weight (kg)", "Rate (PKR)",
    "Amount Cr (+)", "Amount Dt (-)", "Supplier", "Supiler", "Type",
}

USERNAME_RE = re.compile(r"^[a-zA-Z0-9._-]{3,32}$")
RATE_LIMIT_WINDOW_SEC = 60
RATE_LIMIT_MAX_ATTEMPTS = 10
_RATE_BUCKETS: Dict[str, deque] = defaultdict(deque)

app = FastAPI(title="Steel Pulse AI Backend")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

MODEL_BUNDLE: Optional[Any] = None
_DB_READY = False


def _is_postgres(target: str) -> bool:
    return target.startswith(("postgres://", "postgresql://"))


def _get_pg_conn(target: str):
    import psycopg2  # type: ignore

    parsed = urlparse(target)
    sslmode = "require" if "sslmode=" not in target else None
    kwargs: Dict[str, Any] = {
        "host": parsed.hostname,
        "port": parsed.port or 5432,
        "dbname": parsed.path.lstrip("/"),
        "user": parsed.username,
        "password": parsed.password,
    }
    if sslmode:
        kwargs["sslmode"] = sslmode
    return psycopg2.connect(**kwargs)


def _init_users_table() -> None:
    if _is_postgres(DB_TARGET):
        conn = _get_pg_conn(DB_TARGET)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS users (
                        id SERIAL PRIMARY KEY,
                        username VARCHAR(64) UNIQUE NOT NULL,
                        password_hash TEXT NOT NULL,
                        role VARCHAR(16) NOT NULL DEFAULT 'user',
                        created_at BIGINT NOT NULL
                    )
                    """
                )
            conn.commit()
        finally:
            conn.close()
    else:
        conn = sqlite3.connect(DB_TARGET)
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'user',
                    created_at INTEGER NOT NULL
                )
                """
            )
            conn.commit()
        finally:
            conn.close()


def _hash_password(password: str) -> str:
    salt = os.urandom(16).hex()
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000).hex()
    return f"pbkdf2_sha256${salt}${digest}"


def _verify_password(password: str, stored_hash: str) -> bool:
    try:
        algo, salt, expected_hex = stored_hash.split("$", 2)
        if algo != "pbkdf2_sha256":
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000).hex()
        return hmac.compare_digest(actual, expected_hex)
    except ValueError:
        return False


def _get_user_by_username(username: str) -> Optional[Dict[str, Any]]:
    normalized = username.strip().lower()
    if _is_postgres(DB_TARGET):
        conn = _get_pg_conn(DB_TARGET)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, username, password_hash, role FROM users WHERE LOWER(username) = %s",
                    (normalized,),
                )
                row = cur.fetchone()
        finally:
            conn.close()
    else:
        conn = sqlite3.connect(DB_TARGET)
        try:
            row = conn.execute(
                "SELECT id, username, password_hash, role FROM users WHERE LOWER(username) = ?",
                (normalized,),
            ).fetchone()
        finally:
            conn.close()

    if not row:
        return None
    return {"id": int(row[0]), "username": str(row[1]), "password_hash": str(row[2]), "role": str(row[3])}


def _create_user(username: str, password: str, role: str = ROLE_USER) -> Dict[str, Any]:
    clean_username = username.strip()
    pw_hash = _hash_password(password)
    now = int(time.time())
    if _is_postgres(DB_TARGET):
        conn = _get_pg_conn(DB_TARGET)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO users (username, password_hash, role, created_at)
                    VALUES (%s, %s, %s, %s)
                    RETURNING id, username, role
                    """,
                    (clean_username, pw_hash, role, now),
                )
                row = cur.fetchone()
            conn.commit()
        finally:
            conn.close()
    else:
        conn = sqlite3.connect(DB_TARGET)
        try:
            cur = conn.execute(
                "INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
                (clean_username, pw_hash, role, now),
            )
            conn.commit()
            row = (cur.lastrowid, clean_username, role)
        finally:
            conn.close()
    return {"id": int(row[0]), "username": str(row[1]), "role": str(row[2])}


def _enforce_rate_limit(request: Request, bucket_prefix: str) -> None:
    client_ip = request.client.host if request.client else "unknown"
    key = f"{bucket_prefix}:{client_ip}"
    now = time.time()
    q = _RATE_BUCKETS[key]
    while q and now - q[0] > RATE_LIMIT_WINDOW_SEC:
        q.popleft()
    if len(q) >= RATE_LIMIT_MAX_ATTEMPTS:
        raise HTTPException(status_code=429, detail="Too many attempts. Please wait a minute and try again.")
    q.append(now)


def _ensure_initialized() -> None:
    global _DB_READY, MODEL_BUNDLE
    if not _DB_READY:
        init_user_db(DB_TARGET)
        _init_users_table()
        _DB_READY = True
    if MODEL_BUNDLE is None and os.path.exists(EXCEL_PATH):
        MODEL_BUNDLE = train_and_evaluate_reference_model(EXCEL_PATH)


def _auth_secret_ready() -> bool:
    return bool(AUTH_SECRET)


def _sign(payload: str) -> str:
    return hmac.new(AUTH_SECRET.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def _sign_token(user_id: int, username: str, role: str, exp: int) -> str:
    safe_user = username.replace(":", "_")
    payload = f"{user_id}:{safe_user}:{role}:{exp}"
    return f"{payload}:{_sign(payload)}"


def _parse_token(token: str) -> Optional[Tuple[int, str, str]]:
    if not _auth_secret_ready():
        return None
    try:
        payload, sig = token.rsplit(":", 1)
        user_id_str, username, role, exp_str = payload.rsplit(":", 3)
        user_id = int(user_id_str)
        exp = int(exp_str)
    except ValueError:
        return None

    if exp < int(time.time()):
        return None
    if not hmac.compare_digest(sig, _sign(payload)):
        return None
    if role not in (ROLE_OWNER, ROLE_USER):
        return None
    return user_id, username, role


def _bearer_token(authorization: Optional[str]) -> Optional[str]:
    if not authorization or not authorization.startswith("Bearer "):
        return None
    return authorization.removeprefix("Bearer ").strip() or None


def current_session(authorization: Optional[str] = Header(default=None)) -> Optional[Tuple[int, str, str]]:
    token = _bearer_token(authorization)
    if not token:
        return None
    return _parse_token(token)


def require_authenticated_user(authorization: Optional[str] = Header(default=None)) -> Tuple[int, str, str]:
    if not _auth_secret_ready():
        raise HTTPException(status_code=503, detail="Authentication secret is not configured")
    token = _bearer_token(authorization)
    if not token:
        raise HTTPException(status_code=401, detail="Sign in required")
    parsed = _parse_token(token)
    if parsed is None:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    return parsed


def require_owner(session: Tuple[int, str, str] = Depends(require_authenticated_user)) -> Tuple[int, str, str]:
    _, _, role = session
    if role != ROLE_OWNER:
        raise HTTPException(status_code=403, detail="Owner privileges required")
    return session


class AuthRequest(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("username")
    @classmethod
    def _validate_username(cls, value: str) -> str:
        value = value.strip()
        if not USERNAME_RE.match(value):
            raise ValueError("Username must be 3-32 chars (letters, numbers, ., _, -)")
        return value


class LoginRequest(BaseModel):
    username: str
    password: str


class WorkbookCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Workbook name must not be blank")
        return value


class TransactionCreate(BaseModel):
    supplier: str = Field(min_length=1, max_length=120)
    category: str = Field(min_length=1, max_length=60)
    item_type: str = Field(default="Scrap", max_length=40)
    weigh_bridge: str = Field(default="Al-Noor", max_length=80)
    weight_kg: float = Field(ge=0, le=10_000_000)
    rate_pkr: float = Field(ge=0, le=1_000_000)
    debit_pkr: float = Field(default=0.0, ge=0, le=1_000_000_000_000)
    workbook_id: Optional[int] = None

    @field_validator("supplier", "category", "item_type", "weigh_bridge")
    @classmethod
    def _strip_and_require(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value


class TransactionUpdate(BaseModel):
    date: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    supplier: Optional[str] = Field(default=None, min_length=1, max_length=120)
    category: Optional[str] = Field(default=None, min_length=1, max_length=60)
    item_type: Optional[str] = Field(default=None, max_length=40)
    weigh_bridge: Optional[str] = Field(default=None, max_length=80)
    weight_kg: Optional[float] = Field(default=None, ge=0, le=10_000_000)
    rate_pkr: Optional[float] = Field(default=None, ge=0, le=1_000_000)
    credit_pkr: Optional[float] = Field(default=None, ge=0, le=1_000_000_000_000)
    debit_pkr: Optional[float] = Field(default=None, ge=0, le=1_000_000_000_000)


@app.get("/")
def root():
    return {"status": "ok", "service": "Steel Pulse AI Backend"}


@app.post("/api/auth/register")
def register(payload: AuthRequest, request: Request):
    _enforce_rate_limit(request, "register")
    if not _auth_secret_ready():
        raise HTTPException(status_code=503, detail="Authentication secret is not configured")

    _ensure_initialized()
    if payload.username.lower() == OWNER_USERNAME.strip().lower():
        raise HTTPException(status_code=409, detail="Username is reserved")
    if _get_user_by_username(payload.username) is not None:
        raise HTTPException(status_code=409, detail="Username already exists")

    user = _create_user(payload.username, payload.password, role=ROLE_USER)
    exp = int(time.time()) + TOKEN_TTL_SECONDS
    token = _sign_token(user["id"], user["username"], ROLE_USER, exp)
    return {
        "token": token,
        "expires_at": exp,
        "user_id": user["id"],
        "username": user["username"],
        "role": ROLE_USER,
    }


@app.post("/api/auth/login")
def login(payload: LoginRequest, request: Request):
    _enforce_rate_limit(request, "login")
    if not _auth_secret_ready():
        raise HTTPException(status_code=503, detail="Authentication secret is not configured")

    _ensure_initialized()
    submitted_user = payload.username.strip()

    owner_configured = bool(OWNER_PASSWORD)
    if owner_configured:
        user_ok = hmac.compare_digest(submitted_user.encode("utf-8"), OWNER_USERNAME.encode("utf-8"))
        pass_ok = hmac.compare_digest(payload.password.encode("utf-8"), OWNER_PASSWORD.encode("utf-8"))
        if user_ok and pass_ok:
            exp = int(time.time()) + TOKEN_TTL_SECONDS
            token = _sign_token(0, OWNER_USERNAME, ROLE_OWNER, exp)
            return {
                "token": token,
                "expires_at": exp,
                "user_id": 0,
                "username": OWNER_USERNAME,
                "role": ROLE_OWNER,
            }

    user = _get_user_by_username(submitted_user)
    if not user or not _verify_password(payload.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid username or password")

    exp = int(time.time()) + TOKEN_TTL_SECONDS
    token = _sign_token(user["id"], user["username"], user["role"], exp)
    return {
        "token": token,
        "expires_at": exp,
        "user_id": user["id"],
        "username": user["username"],
        "role": user["role"],
    }


@app.get("/api/auth/me")
def whoami(session: Optional[Tuple[int, str, str]] = Depends(current_session)):
    if session is None:
        return {"authenticated": False, "role": ROLE_VIEWER}
    user_id, username, role = session
    return {"authenticated": True, "user_id": user_id, "username": username, "role": role}


@app.get("/api/workbooks")
def get_workbooks(session: Tuple[int, str, str] = Depends(require_authenticated_user)):
    _ensure_initialized()
    user_id, _, _ = session
    return {"workbooks": list_user_workbooks(user_id, DB_TARGET)}


@app.post("/api/workbooks")
def create_workbook(
    payload: WorkbookCreate,
    session: Tuple[int, str, str] = Depends(require_authenticated_user),
):
    _ensure_initialized()
    user_id, _, _ = session
    wb = create_user_workbook(user_id=user_id, name=payload.name, source_type="manual", db_path=DB_TARGET)
    return {"status": "created", "workbook": wb}


@app.delete("/api/workbooks/{workbook_id}")
def remove_workbook(
    workbook_id: int,
    session: Tuple[int, str, str] = Depends(require_authenticated_user),
):
    _ensure_initialized()
    user_id, _, _ = session
    deleted = delete_user_workbook(workbook_id=workbook_id, user_id=user_id, db_path=DB_TARGET)
    if not deleted:
        raise HTTPException(status_code=404, detail="Workbook not found")
    return {"status": "deleted", "id": workbook_id}


@app.get("/api/workbooks/{workbook_id}/export.xlsx")
def export_workbook_xlsx(
    workbook_id: int,
    session: Tuple[int, str, str] = Depends(require_authenticated_user),
):
    _ensure_initialized()
    user_id, _, _ = session
    wb_filter = None if workbook_id == 0 else workbook_id
    df = load_user_dataframe_from_db(DB_TARGET, user_id=user_id, workbook_id=wb_filter)
    xlsx_bytes = export_dataframe_to_xlsx_bytes(df)
    filename = "steelpulse_all_entries.xlsx" if wb_filter is None else f"steelpulse_workbook_{workbook_id}.xlsx"
    return StreamingResponse(
        io.BytesIO(xlsx_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/overview")
def get_overview(
    supplier: str = Query(default="All"),
    workbook_id: Optional[int] = Query(default=None),
    session: Optional[Tuple[int, str, str]] = Depends(current_session),
):
    _ensure_initialized()
    target_uid = session[0] if session else 0
    user_df = load_user_dataframe_from_db(DB_TARGET, user_id=target_uid, workbook_id=workbook_id)
    return build_dashboard_payload(user_df, MODEL_BUNDLE, supplier_filter=supplier)


@app.post("/api/transactions")
def create_transaction(
    payload: TransactionCreate,
    session: Tuple[int, str, str] = Depends(require_authenticated_user),
):
    _ensure_initialized()
    user_id, username, role = session
    credit_amount = payload.weight_kg * payload.rate_pkr
    new_row = pd.DataFrame([
        {
            "Date": pd.Timestamp.today().normalize(),
            "Weigh Bridge": payload.weigh_bridge,
            "Category": payload.category,
            "Weight (kg)": payload.weight_kg,
            "Rate (PKR)": payload.rate_pkr,
            "Amount Cr (+)": credit_amount,
            "Amount Dt (-)": payload.debit_pkr,
            "Supplier": payload.supplier,
            "Type": payload.item_type,
        }
    ])
    save_user_dataframe_to_db(new_row, DB_TARGET, user_id=user_id, workbook_id=payload.workbook_id)
    return {"status": "saved", "credit_pkr": credit_amount, "created_by": username, "role": role}


@app.patch("/api/transactions/{entry_id}")
def patch_transaction(
    entry_id: int,
    payload: TransactionUpdate,
    session: Tuple[int, str, str] = Depends(require_authenticated_user),
):
    _ensure_initialized()
    user_id, _, role = session

    updates: Dict[str, Any] = {}
    if payload.date is not None:
        updates["tx_date"] = payload.date
    if payload.supplier is not None:
        updates["supplier"] = payload.supplier.strip()
    if payload.category is not None:
        updates["category"] = payload.category.strip()
    if payload.item_type is not None:
        updates["item_type"] = payload.item_type.strip()
    if payload.weigh_bridge is not None:
        updates["weigh_bridge"] = payload.weigh_bridge.strip()
    if payload.weight_kg is not None:
        updates["weight_kg"] = float(payload.weight_kg)
    if payload.rate_pkr is not None:
        updates["rate_pkr"] = float(payload.rate_pkr)
    if payload.credit_pkr is not None:
        updates["amount_cr"] = float(payload.credit_pkr)
    if payload.debit_pkr is not None:
        updates["amount_dt"] = float(payload.debit_pkr)

    updated = update_user_entry(
        entry_id=entry_id,
        updates=updates,
        db_path=DB_TARGET,
        user_id=None if role == ROLE_OWNER else user_id,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Entry not found")
    return {"status": "updated", "entry": updated}


@app.delete("/api/transactions/{entry_id}")
def remove_transaction(
    entry_id: int,
    session: Tuple[int, str, str] = Depends(require_authenticated_user),
):
    _ensure_initialized()
    user_id, _, role = session
    deleted = delete_user_entry(
        entry_id,
        DB_TARGET,
        user_id=None if role == ROLE_OWNER else user_id,
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="Entry not found")
    return {"status": "deleted", "id": entry_id}


@app.delete("/api/transactions")
def delete_all_transactions(_: Tuple[int, str, str] = Depends(require_owner)):
    _ensure_initialized()
    clear_user_db(DB_TARGET)
    return {"status": "cleared"}


@app.post("/api/upload-excel")
async def upload_excel(
    file: UploadFile = File(...),
    workbook_id: Optional[int] = Query(default=None),
    session: Tuple[int, str, str] = Depends(require_authenticated_user),
):
    _ensure_initialized()
    user_id, username, _ = session
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if not content:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File is too large (4 MB maximum).")

    try:
        xl = pd.ExcelFile(io.BytesIO(content), engine="openpyxl")
        sheet_name = (
            "Dynamic Steel Data"
            if "Dynamic Steel Data" in xl.sheet_names
            else xl.sheet_names[0]
        )
        uploaded_raw = pd.read_excel(xl, sheet_name=sheet_name)
    except Exception:
        raise HTTPException(status_code=400, detail="Could not read this file. Upload a valid .xlsx spreadsheet.")

    columns = {str(c).strip() for c in uploaded_raw.columns}
    if not columns & UPLOAD_KNOWN_COLUMNS:
        raise HTTPException(
            status_code=400,
            detail="No recognised columns found. Expected headers such as Date, Supplier, Category, Weight (kg), Rate (PKR), Amount Cr (+), Amount Dt (-).",
        )
    if uploaded_raw.empty:
        raise HTTPException(status_code=400, detail="The spreadsheet has no rows.")
    if len(uploaded_raw) > MAX_UPLOAD_ROWS:
        raise HTTPException(status_code=413, detail=f"Too many rows ({MAX_UPLOAD_ROWS:,} maximum).")

    target_wb_id = workbook_id
    if target_wb_id is None:
        wb = create_user_workbook(
            user_id=user_id,
            name=file.filename or "Uploaded Spreadsheet",
            source_type="excel_upload",
            original_filename=file.filename,
            row_count=int(len(uploaded_raw)),
            db_path=DB_TARGET,
        )
        target_wb_id = wb["id"]

    added_count = save_user_dataframe_to_db(
        uploaded_raw,
        DB_TARGET,
        user_id=user_id,
        workbook_id=target_wb_id,
    )
    return {
        "status": "uploaded",
        "rows_added": int(added_count),
        "uploaded_by": username,
        "workbook_id": target_wb_id,
    }


@app.post("/api/reset-user-data")
def reset_user_data(_: Tuple[int, str, str] = Depends(require_owner)):
    _ensure_initialized()
    clear_user_db(DB_TARGET)
    return {"status": "cleared"}