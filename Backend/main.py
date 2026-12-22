import hashlib
import hmac
import io
import os
import time
from typing import Any, Optional

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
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
OWNER_PASSWORD = os.getenv("OWNER_PASSWORD", "change-me")
AUTH_SECRET = os.getenv("AUTH_SECRET", "dev-secret-change-in-prod")
TOKEN_TTL_SECONDS = 60 * 60 * 24 * 7  # 7 days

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


def _sign_token(username: str, exp: int) -> str:
    payload = f"{username}:{exp}"
    sig = hmac.new(AUTH_SECRET.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}:{sig}"


def _verify_token(token: str) -> bool:
    try:
        username, exp_str, sig = token.split(":", 2)
        exp = int(exp_str)
    except ValueError:
        return False

    if exp < int(time.time()):
        return False

    expected = _sign_token(username, exp).split(":", 2)[2]
    return hmac.compare_digest(sig, expected) and hmac.compare_digest(username, OWNER_USERNAME)


def require_owner(authorization: Optional[str] = Header(default=None)) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Owner login required")
    token = authorization.removeprefix("Bearer ").strip()
    if not _verify_token(token):
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    return OWNER_USERNAME


class LoginRequest(BaseModel):
    username: str
    password: str


class TransactionCreate(BaseModel):
    supplier: str
    category: str
    item_type: str = "Scrap"
    weigh_bridge: str = "Al-Noor"
    weight_kg: float
    rate_pkr: float
    debit_pkr: float = 0.0


@app.get("/")
def root():
    return {"status": "ok", "service": "Steel Pulse AI Backend"}


@app.post("/api/auth/login")
def login(payload: LoginRequest):
    user_ok = hmac.compare_digest(payload.username.strip(), OWNER_USERNAME)
    pass_ok = hmac.compare_digest(payload.password, OWNER_PASSWORD)
    if not (user_ok and pass_ok):
        raise HTTPException(status_code=401, detail="Invalid username or password")

    exp = int(time.time()) + TOKEN_TTL_SECONDS
    token = _sign_token(OWNER_USERNAME, exp)
    return {"token": token, "expires_at": exp, "username": OWNER_USERNAME}


@app.get("/api/overview")
def get_overview(
    supplier: str = Query(default="All"),
    _: str = Depends(require_owner),
):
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
    content = await file.read()
    xl = pd.ExcelFile(io.BytesIO(content))
    sheet_name = (
        "Dynamic Steel Data"
        if "Dynamic Steel Data" in xl.sheet_names
        else xl.sheet_names[0]
    )
    uploaded_raw = pd.read_excel(
        io.BytesIO(content), sheet_name=sheet_name, engine="openpyxl"
    )
    added_count = save_user_dataframe_to_db(uploaded_raw, DB_TARGET)
    return {"status": "uploaded", "rows_added": int(added_count)}


@app.post("/api/reset-user-data")
def reset_user_data(_: str = Depends(require_owner)):
    _ensure_initialized()
    clear_user_db(DB_TARGET)
    return {"status": "cleared"}