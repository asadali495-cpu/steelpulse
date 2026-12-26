from __future__ import annotations

import hashlib
import hmac
import io
import json
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import pandas as pd
from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./steelpulse.db").strip()
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg://", 1)
elif DATABASE_URL.startswith("postgresql://") and "+psycopg" not in DATABASE_URL:
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)

SKIP_INIT_DB = os.getenv("SKIP_INIT_DB", "0").strip().lower() in {"1", "true", "yes"}
AUTH_SECRET = os.getenv("STEELPULSE_AUTH_SECRET", "change-me-in-production-env")
TOKEN_TTL_HOURS = int(os.getenv("STEELPULSE_TOKEN_TTL_HOURS", "168"))
ALLOWED_ORIGINS = [
    origin.strip().rstrip("/")
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000",
    ).split(",")
    if origin.strip()
]

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine: Engine = create_engine(
    DATABASE_URL,
    future=True,
    pool_pre_ping=True,
    connect_args=connect_args,
)

app = FastAPI(title="SteelPulse API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> Dict[str, Any]:
    return {"status": "ok", "service": "steelpulse-backend"}


# ---------------------------------------------------------------------------
# Auth & Crypto Helpers
# ---------------------------------------------------------------------------
def hash_password(password: str, salt: Optional[str] = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"{salt}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, expected_hex = stored_hash.split("$", 1)
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return hmac.compare_digest(digest.hex(), expected_hex)


def issue_token(user_id: int, email: str) -> str:
    if user_id <= 0:
        raise ValueError("Invalid user_id")
    exp = int((datetime.now(timezone.utc) + timedelta(hours=TOKEN_TTL_HOURS)).timestamp())
    payload = f"{user_id}:{email}:{exp}"
    sig = hmac.new(AUTH_SECRET.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{user_id}.{exp}.{sig}"


def require_user(authorization: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")

    token = authorization.split(" ", 1)[1].strip()
    parts = token.split(".")
    if len(parts) != 3:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")

    try:
        user_id = int(parts[0])
        exp = int(parts[1])
        sig = parts[2]
    except ValueError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")

    if user_id <= 0 or exp < int(datetime.now(timezone.utc).timestamp()):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired")

    with engine.connect() as conn:
        user = conn.execute(
            text("SELECT id, email, full_name, is_active FROM users WHERE id = :uid"),
            {"uid": user_id},
        ).mappings().first()

    if not user or not user["is_active"]:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account inactive")

    expected_payload = f"{user_id}:{user['email']}:{exp}"
    expected_sig = hmac.new(
        AUTH_SECRET.encode("utf-8"),
        expected_payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(sig, expected_sig):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token signature")

    return {
        "user_id": int(user["id"]),
        "email": user["email"],
        "full_name": user["full_name"],
    }


# ---------------------------------------------------------------------------
# Database Initialization & Ownership Guards
# ---------------------------------------------------------------------------
def init_db() -> None:
    is_sqlite = DATABASE_URL.startswith("sqlite")
    pk_sql = "INTEGER PRIMARY KEY AUTOINCREMENT" if is_sqlite else "SERIAL PRIMARY KEY"

    tables = [
        (
            "users",
            f"""
            CREATE TABLE IF NOT EXISTS users (
                id {pk_sql},
                email VARCHAR(255) NOT NULL UNIQUE,
                full_name VARCHAR(255) NOT NULL,
                password_hash TEXT NOT NULL,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """,
        ),
        (
            "workbooks",
            f"""
            CREATE TABLE IF NOT EXISTS workbooks (
                id {pk_sql},
                user_id INTEGER NOT NULL,
                name VARCHAR(255) NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """,
        ),
        (
            "transactions",
            f"""
            CREATE TABLE IF NOT EXISTS transactions (
                id {pk_sql},
                user_id INTEGER NOT NULL,
                workbook_id INTEGER,
                tx_date VARCHAR(32) NOT NULL,
                weigh_bridge VARCHAR(128) DEFAULT '',
                category VARCHAR(128) DEFAULT 'Scrap',
                weight_kg DOUBLE PRECISION DEFAULT 0,
                rate_pkr DOUBLE PRECISION DEFAULT 0,
                credit_pkr DOUBLE PRECISION DEFAULT 0,
                debit_pkr DOUBLE PRECISION DEFAULT 0,
                supplier VARCHAR(255) DEFAULT 'Unknown',
                tx_type VARCHAR(64) DEFAULT 'Scrap',
                extra_json TEXT DEFAULT '{{}}',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """,
        ),
    ]

    indexes = [
        "CREATE INDEX IF NOT EXISTS idx_wb_user ON workbooks (user_id)",
        "CREATE INDEX IF NOT EXISTS idx_tx_user_wb_date ON transactions (user_id, workbook_id, tx_date)",
    ]

    with engine.connect() as conn:
        for table_name, ddl in tables:
            try:
                if not is_sqlite:
                    exists = conn.execute(
                        text("SELECT to_regclass(:tname)"),
                        {"tname": f"public.{table_name}"},
                    ).scalar()
                    if exists:
                        continue
                with engine.begin() as tx_conn:
                    tx_conn.execute(text(ddl))
            except Exception as exc:
                msg = str(exc).lower()
                if "already exists" in msg or "duplicate key" in msg or "pg_type" in msg:
                    continue
                raise

        for idx_sql in indexes:
            try:
                with engine.begin() as tx_conn:
                    tx_conn.execute(text(idx_sql))
            except Exception:
                continue


def assert_workbook_owner(user_id: int, workbook_id: int) -> None:
    with engine.connect() as conn:
        owner_id = conn.execute(
            text("SELECT user_id FROM workbooks WHERE id = :wid"),
            {"wid": workbook_id},
        ).scalar()
    if owner_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workbook not found")
    if int(owner_id) != int(user_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")


def assert_transaction_owner(user_id: int, entry_id: int) -> None:
    with engine.connect() as conn:
        owner_id = conn.execute(
            text("SELECT user_id FROM transactions WHERE id = :eid"),
            {"eid": entry_id},
        ).scalar()
    if owner_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")
    if int(owner_id) != int(user_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")


@app.on_event("startup")
def on_startup() -> None:
    if SKIP_INIT_DB:
        return
    try:
        init_db()
    except Exception as exc:
        print(f"[startup-db-warning] {exc}")


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------
class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8)
    full_name: str = Field(min_length=1, max_length=255)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class WorkbookCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)


class TransactionPatchRequest(BaseModel):
    tx_date: Optional[str] = None
    weigh_bridge: Optional[str] = None
    category: Optional[str] = None
    weight_kg: Optional[float] = Field(default=None, ge=0)
    rate_pkr: Optional[float] = Field(default=None, ge=0)
    credit_pkr: Optional[float] = Field(default=None, ge=0)
    debit_pkr: Optional[float] = Field(default=None, ge=0)
    supplier: Optional[str] = None
    tx_type: Optional[str] = None


# ---------------------------------------------------------------------------
# Auth Routes
# ---------------------------------------------------------------------------
@app.post("/api/auth/signup", status_code=status.HTTP_201_CREATED)
def signup(req: SignupRequest) -> Dict[str, Any]:
    email_norm = req.email.strip().lower()
    pw_hash = hash_password(req.password)

    with engine.begin() as conn:
        existing = conn.execute(
            text("SELECT id FROM users WHERE email = :email"),
            {"email": email_norm},
        ).scalar()
        if existing is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")

        conn.execute(
            text(
                """
                INSERT INTO users (email, full_name, password_hash, is_active)
                VALUES (:email, :full_name, :pw_hash, TRUE)
                """
            ),
            {"email": email_norm, "full_name": req.full_name.strip(), "pw_hash": pw_hash},
        )
        user = conn.execute(
            text("SELECT id, email, full_name FROM users WHERE email = :email"),
            {"email": email_norm},
        ).mappings().first()

    uid = int(user["id"])
    return {
        "access_token": issue_token(uid, user["email"]),
        "token_type": "bearer",
        "user": {"user_id": uid, "email": user["email"], "full_name": user["full_name"]},
    }


@app.post("/api/auth/login")
def login(req: LoginRequest) -> Dict[str, Any]:
    email_norm = req.email.strip().lower()
    with engine.connect() as conn:
        user = conn.execute(
            text("SELECT id, email, full_name, password_hash, is_active FROM users WHERE email = :email"),
            {"email": email_norm},
        ).mappings().first()

    if not user or not user["is_active"] or not verify_password(req.password, user["password_hash"]):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    uid = int(user["id"])
    return {
        "access_token": issue_token(uid, user["email"]),
        "token_type": "bearer",
        "user": {"user_id": uid, "email": user["email"], "full_name": user["full_name"]},
    }


@app.get("/api/auth/me")
def me(user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    return {"user": user}


# ---------------------------------------------------------------------------
# Workbook Routes (Strictly Scoped to user_id)
# ---------------------------------------------------------------------------
@app.get("/api/workbooks")
def list_workbooks(user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    uid = user["user_id"]
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT w.id, w.name, w.created_at, COUNT(t.id) AS entry_count
                FROM workbooks w
                LEFT JOIN transactions t ON t.workbook_id = w.id AND t.user_id = :uid
                WHERE w.user_id = :uid
                GROUP BY w.id, w.name, w.created_at
                ORDER BY w.id DESC
                """
            ),
            {"uid": uid},
        ).mappings().all()

    return {"workbooks": [dict(r) for r in rows]}


@app.post("/api/workbooks", status_code=status.HTTP_201_CREATED)
def create_workbook(req: WorkbookCreateRequest, user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    uid = user["user_id"]
    clean_name = req.name.strip()
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO workbooks (user_id, name) VALUES (:uid, :name)"),
            {"uid": uid, "name": clean_name},
        )
        row = conn.execute(
            text("SELECT id, user_id, name, created_at FROM workbooks WHERE user_id = :uid ORDER BY id DESC LIMIT 1"),
            {"uid": uid},
        ).mappings().first()
    return {"workbook": dict(row)}


# ---------------------------------------------------------------------------
# Overview, Upload, Patch & Export (Strictly Scoped to user_id)
# ---------------------------------------------------------------------------
COLUMN_ALIASES = {
    "date": "tx_date",
    "tx_date": "tx_date",
    "weigh bridge": "weigh_bridge",
    "kanta": "weigh_bridge",
    "category": "category",
    "grade": "category",
    "weight (kg)": "weight_kg",
    "weight": "weight_kg",
    "rate (pkr)": "rate_pkr",
    "rate": "rate_pkr",
    "amount cr (+)": "credit_pkr",
    "credit": "credit_pkr",
    "amount dt (-)": "debit_pkr",
    "debit": "debit_pkr",
    "supplier": "supplier",
    "supiler": "supplier",
    "vendor": "supplier",
    "type": "tx_type",
}


@app.get("/api/overview")
def get_overview(
    supplier: str = Query(default="All"),
    workbook_id: Optional[int] = Query(default=None),
    user: Dict[str, Any] = Depends(require_user),
) -> Dict[str, Any]:
    uid = user["user_id"]
    params: Dict[str, Any] = {"uid": uid}
    where_clauses = ["user_id = :uid"]

    if workbook_id is not None:
        assert_workbook_owner(uid, workbook_id)
        where_clauses.append("workbook_id = :wid")
        params["wid"] = workbook_id

    if supplier and supplier != "All":
        where_clauses.append("supplier = :supplier")
        params["supplier"] = supplier

    sql = f"""
        SELECT id, workbook_id, tx_date, weigh_bridge, category, weight_kg, rate_pkr,
               credit_pkr, debit_pkr, supplier, tx_type, extra_json
        FROM transactions
        WHERE {' AND '.join(where_clauses)}
        ORDER BY tx_date DESC, id DESC
    """
    with engine.connect() as conn:
        rows = [dict(r) for r in conn.execute(text(sql), params).mappings().all()]

    total_credit = sum(float(r.get("credit_pkr") or 0.0) for r in rows)
    total_debit = sum(float(r.get("debit_pkr") or 0.0) for r in rows)
    total_weight = sum(float(r.get("weight_kg") or 0.0) for r in rows)

    return {
        "owner_user_id": uid,
        "workbook_id": workbook_id,
        "has_user_data": len(rows) > 0,
        "kpis": {
            "entries": len(rows),
            "total_credit_pkr": round(total_credit, 2),
            "total_debit_pkr": round(total_debit, 2),
            "net_balance_pkr": round(total_credit - total_debit, 2),
            "total_weight_kg": round(total_weight, 2),
        },
        "transactions": rows,
    }


@app.post("/api/upload-excel")
async def upload_excel(
    file: UploadFile = File(...),
    workbook_id: Optional[int] = Query(default=None),
    user: Dict[str, Any] = Depends(require_user),
) -> Dict[str, Any]:
    uid = user["user_id"]
    if workbook_id is not None:
        assert_workbook_owner(uid, workbook_id)

    raw_bytes = await file.read()
    try:
        df = pd.read_excel(io.BytesIO(raw_bytes))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid Excel file: {exc}")

    if df.empty:
        raise HTTPException(status_code=400, detail="Uploaded Excel sheet is empty")

    core_fields = {
        "tx_date", "weigh_bridge", "category", "weight_kg",
        "rate_pkr", "credit_pkr", "debit_pkr", "supplier", "tx_type",
    }

    records: List[Dict[str, Any]] = []
    for _, row in df.iterrows():
        mapped: Dict[str, Any] = {}
        extras: Dict[str, Any] = {}

        for col in df.columns:
            clean_col = str(col).strip()
            target = COLUMN_ALIASES.get(clean_col.lower())
            val = row[col]
            if pd.isna(val):
                continue
            py_val = val.item() if hasattr(val, "item") else val
            if target in core_fields and target not in mapped:
                mapped[target] = py_val
            else:
                extras[clean_col] = py_val

        def to_float(v: Any) -> float:
            try:
                num = float(v)
                return num if pd.notna(num) else 0.0
            except (TypeError, ValueError):
                return 0.0

        records.append(
            {
                "user_id": uid,
                "workbook_id": workbook_id,
                "tx_date": str(mapped.get("tx_date", ""))[:32],
                "weigh_bridge": str(mapped.get("weigh_bridge", ""))[:128],
                "category": str(mapped.get("category", "Scrap"))[:128],
                "weight_kg": to_float(mapped.get("weight_kg")),
                "rate_pkr": to_float(mapped.get("rate_pkr")),
                "credit_pkr": to_float(mapped.get("credit_pkr")),
                "debit_pkr": to_float(mapped.get("debit_pkr")),
                "supplier": str(mapped.get("supplier", "Unknown"))[:255],
                "tx_type": str(mapped.get("tx_type", "Scrap"))[:64],
                "extra_json": json.dumps(extras, default=str),
            }
        )

    with engine.begin() as conn:
        for rec in records:
            conn.execute(
                text(
                    """
                    INSERT INTO transactions (
                        user_id, workbook_id, tx_date, weigh_bridge, category,
                        weight_kg, rate_pkr, credit_pkr, debit_pkr, supplier, tx_type, extra_json
                    ) VALUES (
                        :user_id, :workbook_id, :tx_date, :weigh_bridge, :category,
                        :weight_kg, :rate_pkr, :credit_pkr, :debit_pkr, :supplier, :tx_type, :extra_json
                    )
                    """
                ),
                rec,
            )

    return {"status": "imported", "rows_inserted": len(records), "workbook_id": workbook_id}


@app.patch("/api/transactions/{entry_id}")
def patch_transaction(
    entry_id: int,
    req: TransactionPatchRequest,
    user: Dict[str, Any] = Depends(require_user),
) -> Dict[str, Any]:
    uid = user["user_id"]
    assert_transaction_owner(uid, entry_id)

    updates = req.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No fields provided")

    set_clauses = [f"{col} = :{col}" for col in updates]
    params: Dict[str, Any] = {"eid": entry_id, "uid": uid, **updates}

    with engine.begin() as conn:
        conn.execute(
            text(f"UPDATE transactions SET {', '.join(set_clauses)} WHERE id = :eid AND user_id = :uid"),
            params,
        )
        updated = conn.execute(
            text("SELECT * FROM transactions WHERE id = :eid AND user_id = :uid"),
            {"eid": entry_id, "uid": uid},
        ).mappings().first()

    return {"transaction": dict(updated)}


@app.get("/api/export")
def export_xlsx(
    workbook_id: Optional[int] = Query(default=None),
    user: Dict[str, Any] = Depends(require_user),
) -> StreamingResponse:
    uid = user["user_id"]
    params: Dict[str, Any] = {"uid": uid}
    where_sql = "user_id = :uid"
    if workbook_id is not None:
        assert_workbook_owner(uid, workbook_id)
        where_sql += " AND workbook_id = :wid"
        params["wid"] = workbook_id

    with engine.connect() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                text(f"SELECT * FROM transactions WHERE {where_sql} ORDER BY tx_date DESC, id DESC"),
                params,
            ).mappings().all()
        ]

    df = pd.DataFrame(rows)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name="Ledger", index=False)
    buf.seek(0)

    filename = f"steelpulse_user_{uid}_export.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )