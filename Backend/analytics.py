import io
import os
import sqlite3
import time
from typing import Optional

import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error
from sklearn.model_selection import train_test_split

DB_PATH = "steel_ledger.db"


def _get_database_url() -> str:
    return os.getenv("DATABASE_URL", "").strip()


def _is_postgres() -> bool:
    url = _get_database_url()
    return url.startswith("postgres://") or url.startswith("postgresql://")


def _get_conn():
    if _is_postgres():
        import psycopg2

        url = _get_database_url()
        if "sslmode=" not in url:
            sep = "&" if "?" in url else "?"
            url = f"{url}{sep}sslmode=require"
        return psycopg2.connect(url)
    return sqlite3.connect(DB_PATH)


def normalize_dataframe(raw_df: pd.DataFrame) -> pd.DataFrame:
    df = raw_df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    if "Supiler" in df.columns and "Supplier" not in df.columns:
        df.rename(columns={"Supiler": "Supplier"}, inplace=True)

    for col, default in [
        ("id", 0),
        ("Date", pd.Timestamp.today().normalize()),
        ("Weigh Bridge", "Ledger / Non-Weighed"),
        ("Category", "General"),
        ("Weight (kg)", 0.0),
        ("Rate (PKR)", 0.0),
        ("Amount Cr (+)", 0.0),
        ("Amount Dt (-)", 0.0),
        ("Supplier", "Unknown"),
        ("Type", "Scrap"),
    ]:
        if col not in df.columns:
            df[col] = default

    df["id"] = pd.to_numeric(df["id"], errors="coerce").fillna(0).astype(int)
    df["Date"] = pd.to_datetime(df["Date"], errors="coerce").fillna(pd.Timestamp.today().normalize())
    df["Weight (kg)"] = pd.to_numeric(df["Weight (kg)"], errors="coerce").fillna(0.0)
    df["Rate (PKR)"] = pd.to_numeric(df["Rate (PKR)"], errors="coerce").fillna(0.0)
    df["Amount Cr (+)"] = pd.to_numeric(df["Amount Cr (+)"], errors="coerce").fillna(0.0)
    df["Amount Dt (-)"] = pd.to_numeric(df["Amount Dt (-)"], errors="coerce").fillna(0.0)
    df["Weigh Bridge"] = df["Weigh Bridge"].fillna("Ledger / Non-Weighed").astype(str)
    df["Supplier"] = df["Supplier"].fillna("Unknown").astype(str)
    df["Category"] = df["Category"].fillna("General").astype(str)
    df["Type"] = df["Type"].fillna("Scrap").astype(str)
    return df


def train_and_evaluate_reference_model(excel_path: str = "dynamic_steel.xlsx") -> dict:
    if not os.path.exists(excel_path):
        return {
            "training_rows": 0,
            "rate_test_mae_pkr": None,
            "category_avg_rates": {},
            "global_avg_rate": 150.0,
            "w_model": None,
            "c_model": None,
            "weekly_history_len": 0,
            "baseline_weekly_weight": 1000.0,
            "baseline_weekly_credit": 150000.0,
        }

    raw = pd.read_excel(excel_path, sheet_name="Dynamic Steel Data", engine="openpyxl")
    df = normalize_dataframe(raw)

    category_avg_rates: dict[str, float] = {}
    priced = df[(df["Weight (kg)"] > 0) & (df["Rate (PKR)"] > 0)].copy()

    rate_mae = None
    if len(priced) >= 10:
        cat_codes = priced["Category"].astype("category")
        priced["cat_code"] = cat_codes.cat.codes
        X = priced[["Weight (kg)", "cat_code"]].values
        y = priced["Rate (PKR)"].values
        X_train, X_test, y_train, y_test = train_test_split(
            X, y, test_size=0.2, random_state=42
        )
        rate_reg = LinearRegression().fit(X_train, y_train)
        preds = rate_reg.predict(X_test)
        rate_mae = round(float(mean_absolute_error(y_test, preds)), 2)

    for cat, grp in priced.groupby("Category"):
        if len(grp) >= 1:
            category_avg_rates[str(cat)] = float(grp["Rate (PKR)"].mean())

    global_avg_rate = float(priced["Rate (PKR)"].mean()) if len(priced) > 0 else 150.0

    weekly_df = (
        df.assign(Week=df["Date"].dt.to_period("W").apply(lambda p: p.start_time))
        .groupby("Week")[["Weight (kg)", "Amount Cr (+)"]]
        .sum()
        .reset_index()
        .sort_values("Week")
    )

    w_model = None
    c_model = None
    baseline_weekly_weight = float(weekly_df["Weight (kg)"].mean()) if len(weekly_df) > 0 else 1000.0
    baseline_weekly_credit = float(weekly_df["Amount Cr (+)"].mean()) if len(weekly_df) > 0 else 150000.0

    if len(weekly_df) >= 2:
        idx_arr = np.arange(len(weekly_df)).reshape(-1, 1)
        w_model = LinearRegression().fit(idx_arr, weekly_df["Weight (kg)"].values)
        c_model = LinearRegression().fit(idx_arr, weekly_df["Amount Cr (+)"].values)

    return {
        "training_rows": int(len(df)),
        "rate_test_mae_pkr": rate_mae,
        "category_avg_rates": category_avg_rates,
        "global_avg_rate": global_avg_rate,
        "w_model": w_model,
        "c_model": c_model,
        "weekly_history_len": int(len(weekly_df)),
        "baseline_weekly_weight": baseline_weekly_weight,
        "baseline_weekly_credit": baseline_weekly_credit,
    }


def init_user_db(db_path: str = DB_PATH) -> None:
    conn = _get_conn()
    try:
        cur = conn.cursor()
        if _is_postgres():
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS user_workbooks (
                    id SERIAL PRIMARY KEY,
                    user_id INTEGER NOT NULL DEFAULT 0,
                    name TEXT NOT NULL,
                    source_type TEXT NOT NULL DEFAULT 'manual',
                    original_filename TEXT,
                    row_count INTEGER NOT NULL DEFAULT 0,
                    created_at BIGINT NOT NULL
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS user_transactions (
                    id SERIAL PRIMARY KEY,
                    user_id INTEGER NOT NULL DEFAULT 0,
                    workbook_id INTEGER,
                    tx_date TEXT NOT NULL,
                    weigh_bridge TEXT,
                    category TEXT,
                    weight_kg DOUBLE PRECISION DEFAULT 0,
                    rate_pkr DOUBLE PRECISION DEFAULT 0,
                    amount_cr DOUBLE PRECISION DEFAULT 0,
                    amount_dt DOUBLE PRECISION DEFAULT 0,
                    supplier TEXT,
                    item_type TEXT
                )
                """
            )
            cur.execute(
                "ALTER TABLE user_transactions ADD COLUMN IF NOT EXISTS user_id INTEGER NOT NULL DEFAULT 0"
            )
            cur.execute(
                "ALTER TABLE user_transactions ADD COLUMN IF NOT EXISTS workbook_id INTEGER"
            )
        else:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS user_workbooks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL DEFAULT 0,
                    name TEXT NOT NULL,
                    source_type TEXT NOT NULL DEFAULT 'manual',
                    original_filename TEXT,
                    row_count INTEGER NOT NULL DEFAULT 0,
                    created_at INTEGER NOT NULL
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS user_transactions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL DEFAULT 0,
                    workbook_id INTEGER,
                    tx_date TEXT NOT NULL,
                    weigh_bridge TEXT,
                    category TEXT,
                    weight_kg REAL DEFAULT 0,
                    rate_pkr REAL DEFAULT 0,
                    amount_cr REAL DEFAULT 0,
                    amount_dt REAL DEFAULT 0,
                    supplier TEXT,
                    item_type TEXT
                )
                """
            )
            cols = [row[1] for row in cur.execute("PRAGMA table_info(user_transactions)").fetchall()]
            if "user_id" not in cols:
                cur.execute(
                    "ALTER TABLE user_transactions ADD COLUMN user_id INTEGER NOT NULL DEFAULT 0"
                )
            if "workbook_id" not in cols:
                cur.execute(
                    "ALTER TABLE user_transactions ADD COLUMN workbook_id INTEGER"
                )
        conn.commit()
    finally:
        conn.close()


def create_user_workbook(
    user_id: int,
    name: str,
    source_type: str = "manual",
    original_filename: Optional[str] = None,
    row_count: int = 0,
    db_path: str = DB_PATH,
) -> dict:
    clean_name = name.strip()[:120] or "Untitled Workbook"
    now = int(time.time())
    conn = _get_conn()
    try:
        cur = conn.cursor()
        ph = "%s" if _is_postgres() else "?"
        if _is_postgres():
            cur.execute(
                f"""
                INSERT INTO user_workbooks (user_id, name, source_type, original_filename, row_count, created_at)
                VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph})
                RETURNING id, name, source_type, original_filename, row_count, created_at
                """,
                (int(user_id), clean_name, source_type, original_filename, int(row_count), now),
            )
            row = cur.fetchone()
        else:
            cur.execute(
                f"""
                INSERT INTO user_workbooks (user_id, name, source_type, original_filename, row_count, created_at)
                VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph})
                """,
                (int(user_id), clean_name, source_type, original_filename, int(row_count), now),
            )
            wb_id = cur.lastrowid
            row = (wb_id, clean_name, source_type, original_filename, int(row_count), now)
        conn.commit()
    finally:
        conn.close()

    return {
        "id": int(row[0]),
        "name": str(row[1]),
        "source_type": str(row[2]),
        "original_filename": row[3],
        "row_count": int(row[4]),
        "created_at": int(row[5]),
    }


def list_user_workbooks(user_id: int, db_path: str = DB_PATH) -> list[dict]:
    conn = _get_conn()
    try:
        cur = conn.cursor()
        ph = "%s" if _is_postgres() else "?"
        cur.execute(
            f"""
            SELECT
                w.id,
                w.name,
                w.source_type,
                w.original_filename,
                w.row_count,
                w.created_at,
                COUNT(t.id) AS live_entries
            FROM user_workbooks w
            LEFT JOIN user_transactions t
                ON t.workbook_id = w.id AND t.user_id = w.user_id
            WHERE w.user_id = {ph}
            GROUP BY w.id, w.name, w.source_type, w.original_filename, w.row_count, w.created_at
            ORDER BY w.created_at DESC, w.id DESC
            """,
            (int(user_id),),
        )
        rows = cur.fetchall()
    finally:
        conn.close()

    return [
        {
            "id": int(r[0]),
            "name": str(r[1]),
            "source_type": str(r[2]),
            "original_filename": r[3],
            "row_count": int(r[4] or 0),
            "created_at": int(r[5] or 0),
            "live_entries": int(r[6] or 0),
        }
        for r in rows
    ]


def delete_user_workbook(workbook_id: int, user_id: int, db_path: str = DB_PATH) -> bool:
    conn = _get_conn()
    try:
        cur = conn.cursor()
        ph = "%s" if _is_postgres() else "?"
        cur.execute(
            f"DELETE FROM user_transactions WHERE workbook_id = {ph} AND user_id = {ph}",
            (int(workbook_id), int(user_id)),
        )
        cur.execute(
            f"DELETE FROM user_workbooks WHERE id = {ph} AND user_id = {ph}",
            (int(workbook_id), int(user_id)),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def clear_user_db(db_path: str = DB_PATH, user_id: Optional[int] = None) -> None:
    conn = _get_conn()
    try:
        cur = conn.cursor()
        ph = "%s" if _is_postgres() else "?"
        if user_id is None:
            if _is_postgres():
                cur.execute("TRUNCATE TABLE user_transactions RESTART IDENTITY")
            else:
                cur.execute("DELETE FROM user_transactions")
        else:
            cur.execute(f"DELETE FROM user_transactions WHERE user_id = {ph}", (user_id,))
        conn.commit()
    finally:
        conn.close()


def delete_user_entry(entry_id: int, db_path: str = DB_PATH, user_id: Optional[int] = None) -> bool:
    conn = _get_conn()
    try:
        cur = conn.cursor()
        ph = "%s" if _is_postgres() else "?"
        if user_id is None:
            cur.execute(f"DELETE FROM user_transactions WHERE id = {ph}", (entry_id,))
        else:
            cur.execute(
                f"DELETE FROM user_transactions WHERE id = {ph} AND user_id = {ph}",
                (entry_id, user_id),
            )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()

def update_user_entry(
    entry_id: int,
    updates: dict,
    db_path: str = DB_PATH,
    user_id: Optional[int] = None,
) -> Optional[dict]:
    allowed_fields = {
        "tx_date",
        "weigh_bridge",
        "category",
        "weight_kg",
        "rate_pkr",
        "amount_cr",
        "amount_dt",
        "supplier",
        "item_type",
    }
    clean = {k: v for k, v in updates.items() if k in allowed_fields and v is not None}
    if not clean:
        return None

    ph = "%s" if _is_postgres() else "?"
    conn = _get_conn()
    try:
        cur = conn.cursor()

        # Fetch existing row first (scoped by user_id unless owner passes None)
        if user_id is None:
            cur.execute(
                f"SELECT id, user_id, weight_kg, rate_pkr, amount_cr, amount_dt, category FROM user_transactions WHERE id = {ph}",
                (int(entry_id),),
            )
        else:
            cur.execute(
                f"SELECT id, user_id, weight_kg, rate_pkr, amount_cr, amount_dt, category FROM user_transactions WHERE id = {ph} AND user_id = {ph}",
                (int(entry_id), int(user_id)),
            )
        existing = cur.fetchone()
        if not existing:
            return None

        old_weight = float(existing[2] or 0.0)
        old_rate = float(existing[3] or 0.0)
        new_weight = float(clean.get("weight_kg", old_weight))
        new_rate = float(clean.get("rate_pkr", old_rate))
        new_category = str(clean.get("category", existing[6] or ""))

        # Auto-recalculate credit if weight or rate changed and caller didn't explicitly override amount_cr
        if (
            "amount_cr" not in clean
            and ("weight_kg" in clean or "rate_pkr" in clean)
            and new_category.lower() != "payment"
        ):
            clean["amount_cr"] = round(new_weight * new_rate, 2)

        assignments = ", ".join(f"{col} = {ph}" for col in clean.keys())
        params = list(clean.values()) + [int(entry_id)]
        where_clause = f"WHERE id = {ph}"
        if user_id is not None:
            where_clause += f" AND user_id = {ph}"
            params.append(int(user_id))

        cur.execute(f"UPDATE user_transactions SET {assignments} {where_clause}", tuple(params))
        conn.commit()
        if cur.rowcount <= 0:
            return None

        return {
            "id": int(entry_id),
            "weight_kg": new_weight,
            "rate_pkr": new_rate,
            "amount_cr": float(clean.get("amount_cr", existing[4] or 0.0)),
            "amount_dt": float(clean.get("amount_dt", existing[5] or 0.0)),
        }
    finally:
        conn.close()

def save_user_dataframe_to_db(
    df: pd.DataFrame,
    db_path: str = DB_PATH,
    user_id: int = 0,
    workbook_id: Optional[int] = None,
) -> int:
    cleaned = normalize_dataframe(df)
    rows = [
        (
            int(user_id),
            int(workbook_id) if workbook_id is not None else None,
            row["Date"].strftime("%Y-%m-%d"),
            row["Weigh Bridge"],
            row["Category"],
            float(row["Weight (kg)"]),
            float(row["Rate (PKR)"]),
            float(row["Amount Cr (+)"]),
            float(row["Amount Dt (-)"]),
            row["Supplier"],
            row["Type"],
        )
        for _, row in cleaned.iterrows()
    ]
    conn = _get_conn()
    try:
        cur = conn.cursor()
        ph = "%s" if _is_postgres() else "?"
        cur.executemany(
            f"""
            INSERT INTO user_transactions (
                user_id, workbook_id, tx_date, weigh_bridge, category, weight_kg, rate_pkr,
                amount_cr, amount_dt, supplier, item_type
            ) VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph})
            """,
            rows,
        )
        conn.commit()
        return len(rows)
    finally:
        conn.close()


def load_user_dataframe_from_db(
    db_path: str = DB_PATH,
    user_id: int = 0,
    workbook_id: Optional[int] = None,
) -> pd.DataFrame:
    conn = _get_conn()
    try:
        ph = "%s" if _is_postgres() else "?"
        where_sql = f"WHERE user_id = {ph}"
        params: list = [int(user_id)]
        if workbook_id is not None:
            where_sql += f" AND workbook_id = {ph}"
            params.append(int(workbook_id))

        sql = f"""
            SELECT
                id,
                tx_date AS "Date",
                weigh_bridge AS "Weigh Bridge",
                category AS "Category",
                weight_kg AS "Weight (kg)",
                rate_pkr AS "Rate (PKR)",
                amount_cr AS "Amount Cr (+)",
                amount_dt AS "Amount Dt (-)",
                supplier AS "Supplier",
                item_type AS "Type"
            FROM user_transactions
            {where_sql}
            ORDER BY tx_date ASC, id ASC
        """
        if _is_postgres():
            cur = conn.cursor()
            cur.execute(sql, tuple(params))
            rows = cur.fetchall()
            cols = [desc[0] for desc in cur.description]
            query_df = pd.DataFrame(rows, columns=cols)
        else:
            query_df = pd.read_sql_query(sql, conn, params=tuple(params))
    finally:
        conn.close()
    return normalize_dataframe(query_df)


def export_dataframe_to_xlsx_bytes(df: pd.DataFrame) -> bytes:
    cleaned = normalize_dataframe(df)
    export_cols = [
        "Date",
        "Supplier",
        "Category",
        "Type",
        "Weigh Bridge",
        "Weight (kg)",
        "Rate (PKR)",
        "Amount Cr (+)",
        "Amount Dt (-)",
    ]
    out_df = cleaned[export_cols].copy()
    out_df["Date"] = out_df["Date"].dt.strftime("%Y-%m-%d")

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        out_df.to_excel(writer, sheet_name="Dynamic Steel Data", index=False)
    buf.seek(0)
    return buf.getvalue()


def build_dashboard_payload(
    user_df: pd.DataFrame,
    model_bundle: dict,
    supplier_filter: str = "",
) -> dict:
    cat_rates = model_bundle.get("category_avg_rates", {})
    global_rate = model_bundle.get("global_avg_rate", 150.0)
    w_model = model_bundle.get("w_model")
    c_model = model_bundle.get("c_model")
    hist_len = model_bundle.get("weekly_history_len", 0)
    base_w = model_bundle.get("baseline_weekly_weight", 1000.0)
    base_c = model_bundle.get("baseline_weekly_credit", 150000.0)

    has_user_data = len(user_df) > 0
    all_suppliers = (
        sorted([s for s in user_df["Supplier"].dropna().unique().tolist() if str(s).strip() != ""])
        if has_user_data
        else []
    )

    filtered_df = user_df.copy()
    clean_filter = (supplier_filter or "").strip()
    if has_user_data and clean_filter and clean_filter.lower() != "all":
        filtered_df = filtered_df[
            filtered_df["Supplier"].str.contains(clean_filter, case=False, na=False)
        ]

    total_weight = float(filtered_df["Weight (kg)"].sum()) if len(filtered_df) > 0 else 0.0
    total_credit = float(filtered_df["Amount Cr (+)"].sum()) if len(filtered_df) > 0 else 0.0
    total_debit = float(filtered_df["Amount Dt (-)"].sum()) if len(filtered_df) > 0 else 0.0
    net_balance = total_credit - total_debit

    monthly_summary = []
    if len(filtered_df) > 0:
        monthly_df = (
            filtered_df.assign(Month=filtered_df["Date"].dt.to_period("M").astype(str))
            .groupby("Month")[["Weight (kg)", "Amount Cr (+)", "Amount Dt (-)"]]
            .sum()
            .reset_index()
            .sort_values("Month")
        )
        monthly_df["Net Balance"] = monthly_df["Amount Cr (+)"] - monthly_df["Amount Dt (-)"]
        monthly_summary = [
            {
                "month": row["Month"],
                "weight_kg": round(float(row["Weight (kg)"]), 1),
                "credit_pkr": round(float(row["Amount Cr (+)"]), 0),
                "debit_pkr": round(float(row["Amount Dt (-)"]), 0),
                "net_pkr": round(float(row["Net Balance"]), 0),
            }
            for _, row in monthly_df.iterrows()
        ]

    weigh_bridge_summary = []
    if len(filtered_df) > 0:
        wb_df = (
            filtered_df.groupby("Weigh Bridge", dropna=False)
            .agg(
                entries=("Weight (kg)", "count"),
                weight_kg=("Weight (kg)", "sum"),
                credit_pkr=("Amount Cr (+)", "sum"),
            )
            .reset_index()
            .sort_values(by="weight_kg", ascending=False)
        )
        weigh_bridge_summary = [
            {
                "weigh_bridge": str(row["Weigh Bridge"]),
                "entries": int(row["entries"]),
                "weight_kg": round(float(row["weight_kg"]), 1),
                "credit_pkr": round(float(row["credit_pkr"]), 0),
            }
            for _, row in wb_df.iterrows()
        ]

    suppliers_list = []
    if has_user_data:
        suppliers_df = (
            user_df.groupby("Supplier", dropna=False)[["Weight (kg)", "Amount Cr (+)", "Amount Dt (-)"]]
            .sum()
            .reset_index()
        )
        suppliers_df["Net Balance"] = suppliers_df["Amount Cr (+)"] - suppliers_df["Amount Dt (-)"]
        suppliers_df["Settled %"] = np.where(
            suppliers_df["Amount Cr (+)"] > 0,
            np.clip((suppliers_df["Amount Dt (-)"] / suppliers_df["Amount Cr (+)"]) * 100, 0, 100).round(0),
            0,
        )

        priced_by_sup = (
            user_df[(user_df["Weight (kg)"] > 0) & (user_df["Rate (PKR)"] > 0)]
            .groupby("Supplier")["Rate (PKR)"]
            .mean()
            .to_dict()
        )
        suppliers_df["Avg Rate"] = suppliers_df["Supplier"].map(
            lambda s: round(float(priced_by_sup.get(s, 0.0)), 1)
        )
        suppliers_df = suppliers_df.sort_values(by="Net Balance", ascending=False)
        if clean_filter and clean_filter.lower() != "all":
            suppliers_df = suppliers_df[
                suppliers_df["Supplier"].str.contains(clean_filter, case=False, na=False)
            ]
        suppliers_list = suppliers_df.head(12).to_dict(orient="records")

    category_summary = []
    if len(filtered_df) > 0:
        categories_df = (
            filtered_df.groupby("Category", dropna=False)[["Weight (kg)", "Amount Cr (+)", "Amount Dt (-)"]]
            .sum()
            .reset_index()
            .sort_values(by="Amount Cr (+)", ascending=False)
        )
        category_summary = [
            {
                "category": str(row["Category"]),
                "weight_kg": round(float(row["Weight (kg)"]), 1),
                "credit_pkr": round(float(row["Amount Cr (+)"]), 0),
                "debit_pkr": round(float(row["Amount Dt (-)"]), 0),
            }
            for _, row in categories_df.iterrows()
        ]

    daily_series = []
    if len(filtered_df) > 0:
        daily_df = (
            filtered_df.groupby(filtered_df["Date"].dt.strftime("%Y-%m-%d"))[
                ["Amount Cr (+)", "Amount Dt (-)", "Weight (kg)"]
            ]
            .sum()
            .reset_index()
            .rename(columns={"Date": "date"})
            .sort_values("date")
        )
        daily_series = [
            {
                "date": row["date"],
                "credit": round(float(row["Amount Cr (+)"]), 0),
                "debit": round(float(row["Amount Dt (-)"]), 0),
                "weight_kg": round(float(row["Weight (kg)"]), 1),
            }
            for _, row in daily_df.iterrows()
        ]

    alerts = []
    priced_user = filtered_df[(filtered_df["Weight (kg)"] > 0) & (filtered_df["Rate (PKR)"] > 0)]
    for _, row in priced_user.iterrows():
        cat = str(row["Category"])
        ref_rate = cat_rates.get(cat, global_rate)
        entry_rate = float(row["Rate (PKR)"])
        if ref_rate > 0 and entry_rate > ref_rate * 1.10:
            pct_above = ((entry_rate - ref_rate) / ref_rate) * 100
            est_extra = (entry_rate - ref_rate) * float(row["Weight (kg)"])
            alerts.append({
                "type": "Rate Spike",
                "headline": f"Rate Above Trained Baseline: {cat} ({row['Supplier']})",
                "detail": f"Entered {entry_rate:,.1f} PKR/kg vs trained {cat} average {ref_rate:,.1f} PKR/kg (+{pct_above:.1f}%). Est. excess: {est_extra:,.0f} PKR.",
                "recommendation": f"Challenge {entry_rate:,.1f} PKR/kg rate with {row['Supplier']} or source {cat} near {ref_rate:,.0f} PKR/kg.",
            })

    if has_user_data and base_c > 0:
        for s_row in suppliers_list:
            open_bal = float(s_row.get("Net Balance", 0))
            if open_bal > base_c:
                alerts.append({
                    "type": "Settlement Exposure",
                    "headline": f"High Open Balance: {s_row['Supplier']}",
                    "detail": f"Unsettled net balance is {open_bal:,.0f} PKR ({s_row.get('Settled %', 0)}% settled via debit).",
                    "recommendation": f"Reconcile ledger and schedule payment/credit terms with {s_row['Supplier']}.",
                })

    forecast = []
    if len(filtered_df) > 0:
        user_weekly = (
            filtered_df.assign(Week=filtered_df["Date"].dt.to_period("W").apply(lambda p: p.start_time))
            .groupby("Week")[["Weight (kg)", "Amount Cr (+)"]]
            .sum()
            .reset_index()
            .sort_values("Week")
        )

        latest_user_w = float(user_weekly["Weight (kg)"].iloc[-1])
        latest_user_week = user_weekly["Week"].iloc[-1].strftime("%Y-%m-%d")
        expected_pace_w = (
            max(0.0, float(w_model.predict(np.array([[hist_len]]))[0]))
            if w_model is not None and hist_len > 0
            else base_w
        )
        if expected_pace_w > 0 and latest_user_w < expected_pace_w * 0.85:
            shortfall_pct = ((expected_pace_w - latest_user_w) / expected_pace_w) * 100
            alerts.insert(0, {
                "type": "Forecast Miss",
                "headline": f"Forecast Miss Alert ({latest_user_week})",
                "detail": f"Recorded weight ({latest_user_w:,.0f} kg) is {shortfall_pct:.1f}% below model expectation ({expected_pace_w:,.0f} kg).",
                "recommendation": "Increase material intake or verify pending supplier deliveries to stay on forecast.",
            })

        last_week = user_weekly["Week"].iloc[-1]
        for step in range(1, 5):
            if w_model is not None and c_model is not None and hist_len > 0:
                idx_val = np.array([[hist_len - 1 + step]])
                pred_w = max(0.0, float(w_model.predict(idx_val)[0]))
                pred_c = max(0.0, float(c_model.predict(idx_val)[0]))
            else:
                pred_w = base_w
                pred_c = base_c
            forecast.append({
                "week_start": (last_week + pd.Timedelta(weeks=step)).strftime("%Y-%m-%d"),
                "projected_weight_kg": round(pred_w, 1),
                "projected_credit_pkr": round(pred_c, 0),
            })

    recent_entries = []
    if len(filtered_df) > 0:
        recent_df = filtered_df.sort_values(by=["Date", "id"], ascending=[False, False]).head(15)
        recent_entries = [
            {
                "id": int(r["id"]),
                "date": r["Date"].strftime("%Y-%m-%d"),
                "supplier": str(r["Supplier"]),
                "category": str(r["Category"]),
                "weigh_bridge": str(r["Weigh Bridge"]),
                "weight_kg": round(float(r["Weight (kg)"]), 1),
                "rate_pkr": round(float(r["Rate (PKR)"]), 1),
                "credit_pkr": round(float(r["Amount Cr (+)"]), 0),
                "debit_pkr": round(float(r["Amount Dt (-)"]), 0),
            }
            for _, r in recent_df.iterrows()
        ]

    export_rows = []
    if len(filtered_df) > 0:
        export_df = filtered_df.drop(columns=["id"], errors="ignore").copy()
        export_df["Date"] = export_df["Date"].dt.strftime("%Y-%m-%d")
        export_rows = export_df.to_dict(orient="records")

    return {
        "has_user_data": has_user_data,
        "model_info": {
            "training_rows": model_bundle.get("training_rows", 0),
            "rate_test_mae_pkr": model_bundle.get("rate_test_mae_pkr"),
        },
        "active_supplier": clean_filter if clean_filter else "All",
        "all_suppliers": all_suppliers,
        "kpis": {
            "total_weight_kg": round(total_weight, 1),
            "total_credit_pkr": round(total_credit, 0),
            "total_debit_pkr": round(total_debit, 0),
            "net_balance_pkr": round(net_balance, 0),
            "total_entries": int(len(filtered_df)),
        },
        "alerts": alerts[:6],
        "forecast": forecast,
        "monthly_summary": monthly_summary,
        "weigh_bridge_summary": weigh_bridge_summary,
        "category_summary": category_summary,
        "suppliers": suppliers_list,
        "daily_series": daily_series,
        "recent_entries": recent_entries,
        "export_rows": export_rows,
    }