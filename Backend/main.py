import io
from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import pandas as pd
from analytics import (
    train_and_evaluate_reference_model,
    init_user_db,
    delete_user_entry,
    load_user_dataframe_from_db,
    save_user_dataframe_to_db,
    build_dashboard_payload,
)

app = FastAPI(title="Steel Pulse AI Backend")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

init_user_db("steel_ledger.db")
MODEL_BUNDLE = train_and_evaluate_reference_model("dynamic_steel.xlsx")


class TransactionCreate(BaseModel):
    supplier: str
    category: str
    item_type: str = "Scrap"
    weigh_bridge: str = "Al-Noor"
    weight_kg: float
    rate_pkr: float
    debit_pkr: float = 0.0


@app.get("/api/overview")
def get_overview(supplier: str = Query(default="All")):
    user_df = load_user_dataframe_from_db("steel_ledger.db")
    return build_dashboard_payload(user_df, MODEL_BUNDLE, supplier_filter=supplier)


@app.post("/api/transactions")
def create_transaction(payload: TransactionCreate):
    credit_amount = payload.weight_kg * payload.rate_pkr
    new_row = pd.DataFrame([{
        "Date": pd.Timestamp.today().normalize(),
        "Weigh Bridge": payload.weigh_bridge,
        "Category": payload.category,
        "Weight (kg)": payload.weight_kg,
        "Rate (PKR)": payload.rate_pkr,
        "Amount Cr (+)": credit_amount,
        "Amount Dt (-)": payload.debit_pkr,
        "Supplier": payload.supplier,
        "Type": payload.item_type,
    }])
    save_user_dataframe_to_db(new_row, "steel_ledger.db")
    return {"status": "saved", "credit_pkr": credit_amount}


@app.delete("/api/transactions/{entry_id}")
def remove_transaction(entry_id: int):
    deleted = delete_user_entry(entry_id, "steel_ledger.db")
    if not deleted:
        raise HTTPException(status_code=404, detail="Entry not found")
    return {"status": "deleted", "id": entry_id}


@app.post("/api/upload-excel")
async def upload_excel(file: UploadFile = File(...)):
    content = await file.read()
    xl = pd.ExcelFile(io.BytesIO(content))
    sheet_name = "Dynamic Steel Data" if "Dynamic Steel Data" in xl.sheet_names else xl.sheet_names[0]
    uploaded_raw = pd.read_excel(io.BytesIO(content), sheet_name=sheet_name, engine="openpyxl")
    added_count = save_user_dataframe_to_db(uploaded_raw, "steel_ledger.db")
    return {"status": "uploaded", "rows_added": int(added_count)}


@app.post("/api/reset-user-data")
def reset_user_data():
    clear_user_db("steel_ledger.db")
    return {"status": "cleared"}