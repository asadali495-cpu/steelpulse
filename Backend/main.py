import hashlib
import hmac
import io
import os
import time
from typing import Any, Optional

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator
import pandas as pd

from analytics import (
    build_dashboard_payload,
    clear_user_db,
    delete_user_entry,
    init_user_db,
    load_user_dataframe_from_db,
    save_user_dataframe_to_db,
    train_and_evaluate_reference_model,
)

DB_TARGET = os.getenv("DATABASE_URL") or "steel_ledger.db"
EXCEL_PATH = "dynamic_steel.xlsx"

OWNER_USERNAME = os.getenv("OWNER_USERNAME", "admin")
OWNER_PASSWORD = os.getenv("OWNER_PASSWORD", "")
AUTH_SECRET = os.getenv("AUTH_SECRET", "")
TOKEN_TTL_SECONDS = 60 * 60 * 24 * 7  # 7 days
ROLE_OWNER = "owner"
ROLE_VIEWER = "viewer"

MAX_UPLOAD_BYTES = 4 * 1024 * 1024  # Vercel rejects request bodies above ~4.5 MB anyway
MAX_UPLOAD_ROWS = 20_000
UPLOAD_KNOWN_COLUMNS = {
    "Date", "Weigh Bridge", "Category", "Weight (kg)", "Rate (PKR)",
    "Amount Cr (+)", "Amount Dt (-)", "Supplier", "Supiler", "Type",
}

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


def _ensure_initialized() -> None:
    global _DB_READY, MODEL_BUNDLE
    if not _DB_READY:
        init_user_db(DB_TARGET)
        _DB_READY = True
    if MODEL_BUNDLE is None and os.path.exists(EXCEL_PATH):
        MODEL_BUNDLE = train_and_evaluate_reference_model(EXCEL_PATH)


def _owner_auth_configured() -> bool:
    return bool(OWNER_PASSWORD and AUTH_SECRET)


def _sign(payload: str) -> str:
    return hmac.new(AUTH_SECRET.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def _sign_token(username: str, exp: int, role: str = ROLE_OWNER) -> str:
    payload = f"{username}:{role}:{exp}"
    return f"{payload}:{_sign(payload)}"


def _read_token_role(token: str) -> Optional[str]:
    """Return the role carried by a valid, unexpired token, or None if it is not valid."""
    if not _owner_auth_configured():
        return None
    try:
        payload, sig = token.rsplit(":", 1)
        username, role, exp_str = payload.rsplit(":", 2)
        exp = int(exp_str)
    except ValueError:
        return None

    if exp < int(time.time()):
        return None
    if not hmac.compare_digest(sig, _sign(payload)):
        return None
    if not hmac.compare_digest(username, OWNER_USERNAME):
        return None
    return role


def _bearer_token(authorization: Optional[str]) -> Optional[str]:
    if not authorization or not authorization.startswith("Bearer "):
        return None
    return authorization.removeprefix("Bearer ").strip() or None


def current_role(authorization: Optional[str] = Header(default=None)) -> str:
    """Read-only access is public; a valid owner token upgrades the caller to owner."""
    token = _bearer_token(authorization)
    if token and _read_token_role(token) == ROLE_OWNER:
        return ROLE_OWNER
    return ROLE_VIEWER


def require_owner(authorization: Optional[str] = Header(default=None)) -> str:
    """Guard for every mutating endpoint."""
    if not _owner_auth_configured():
        raise HTTPException(status_code=503, detail="Owner authentication is not configured")
    token = _bearer_token(authorization)
    if not token:
        raise HTTPException(status_code=401, detail="Owner login required")
    role = _read_token_role(token)
    if role is None:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    if role != ROLE_OWNER:
        raise HTTPException(status_code=403, detail="Owner role required")
    return OWNER_USERNAME


class LoginRequest(BaseModel):
    username: str
    password: str


class TransactionCreate(BaseModel):
    supplier: str = Field(min_length=1, max_length=120)
    category: str = Field(min_length=1, max_length=60)
    item_type: str = Field(default="Scrap", max_length=40)
    weigh_bridge: str = Field(default="Al-Noor", max_length=80)
    weight_kg: float = Field(ge=0, le=10_000_000)
    rate_pkr: float = Field(ge=0, le=1_000_000)
    debit_pkr: float = Field(default=0.0, ge=0, le=1_000_000_000_000)

    @field_validator("supplier", "category", "item_type", "weigh_bridge")
    @classmethod
    def _strip_and_require(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value


@app.get("/")
def root():
    return {"status": "ok", "service": "Steel Pulse AI Backend"}


@app.post("/api/auth/login")
def login(payload: LoginRequest):
    if not _owner_auth_configured():
        raise HTTPException(status_code=503, detail="Owner authentication is not configured")

    user_ok = hmac.compare_digest(payload.username.strip().encode("utf-8"), OWNER_USERNAME.encode("utf-8"))
    pass_ok = hmac.compare_digest(payload.password.encode("utf-8"), OWNER_PASSWORD.encode("utf-8"))
    if not (user_ok and pass_ok):
        raise HTTPException(status_code=401, detail="Invalid username or password")

    exp = int(time.time()) + TOKEN_TTL_SECONDS
    token = _sign_token(OWNER_USERNAME, exp, ROLE_OWNER)
    return {"token": token, "expires_at": exp, "username": OWNER_USERNAME, "role": ROLE_OWNER}


@app.get("/api/auth/me")
def whoami(role: str = Depends(current_role)):
    return {"role": role}


@app.get("/api/overview")
def get_overview(supplier: str = Query(default="All")):
    _ensure_initialized()
    user_df = load_user_dataframe_from_db(DB_TARGET)
    return build_dashboard_payload(user_df, MODEL_BUNDLE, supplier_filter=supplier)


@app.post("/api/transactions")
def create_transaction(payload: TransactionCreate, _: str = Depends(require_owner)):
    _ensure_initialized()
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
    save_user_dataframe_to_db(new_row, DB_TARGET)
    return {"status": "saved", "credit_pkr": credit_amount}


@app.delete("/api/transactions/{entry_id}")
def remove_transaction(entry_id: int, _: str = Depends(require_owner)):
    _ensure_initialized()
    deleted = delete_user_entry(entry_id, DB_TARGET)
    if not deleted:
        raise HTTPException(status_code=404, detail="Entry not found")
    return {"status": "deleted", "id": entry_id}


@app.delete("/api/transactions")
def delete_all_transactions(_: str = Depends(require_owner)):
    _ensure_initialized()
    clear_user_db(DB_TARGET)
    return {"status": "cleared"}


@app.post("/api/upload-excel")
async def upload_excel(file: UploadFile = File(...), _: str = Depends(require_owner)):
    _ensure_initialized()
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

    added_count = save_user_dataframe_to_db(uploaded_raw, DB_TARGET)
    return {"status": "uploaded", "rows_added": int(added_count)}


@app.post("/api/reset-user-data")
def reset_user_data(_: str = Depends(require_owner)):
    _ensure_initialized()
    clear_user_db(DB_TARGET)
    return {"status": "cleared"}
