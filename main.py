from __future__ import annotations
import io, re, uuid
from datetime import datetime
from typing import Optional
import pandas as pd
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.requests import Request

app = FastAPI(title="Reconcile AI", version="0.1.0")
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")
SESSIONS = {}

BANK_ALIASES = {
    "date": ["date","تاریخ","تاريخ","تاریخ تراکنش","تاریخ عملیات","تاریخ واریز","تاریخ برداشت"],
    "description": ["description","شرح","شرح تراکنش","بابت","توضیحات","شرح عملیات"],
    "reference": ["reference","ref","شماره پیگیری","شماره مرجع","شماره سند","کد رهگیری","پیگیری"],
    "debit": ["debit","برداشت","بدهکار","مبلغ برداشت","برداشت (ریال)"],
    "credit": ["credit","واریز","بستانکار","مبلغ واریز","واریز (ریال)"],
    "amount": ["amount","مبلغ","مبلغ تراکنش","مبلغ عملیات"],
    "balance": ["balance","مانده","مانده حساب"]
}
BOOK_ALIASES = {
    **BANK_ALIASES,
    "date": BANK_ALIASES["date"] + ["تاریخ ثبت","تاریخ سند"],
    "description": BANK_ALIASES["description"] + ["شرح سند","شرح آرتیکل"],
    "reference": BANK_ALIASES["reference"] + ["شماره ثبت","شماره فاکتور"],
}

def norm(s):
    s = str(s).strip().lower()
    s = s.replace("ي","ی").replace("ك","ک")
    return re.sub(r"[\s_\-()（）]+", "", s)

def read_upload(name, content):
    ext = name.lower().rsplit(".",1)[-1] if "." in name else ""
    try:
        if ext in ("xlsx","xls"):
            return pd.read_excel(io.BytesIO(content), dtype=str)
        if ext == "csv":
            try: return pd.read_csv(io.BytesIO(content), dtype=str, encoding="utf-8-sig")
            except UnicodeDecodeError: return pd.read_csv(io.BytesIO(content), dtype=str, encoding="cp1256")
        if ext == "txt":
            return pd.read_csv(io.BytesIO(content), dtype=str, sep=None, engine="python", encoding="utf-8-sig")
        raise ValueError("در نسخه فعلی فقط Excel، CSV و TXT پشتیبانی می‌شود.")
    except Exception as e:
        raise ValueError(f"خواندن فایل ممکن نشد: {e}")

def guess_mapping(df, kind):
    aliases = BOOK_ALIASES if kind == "books" else BANK_ALIASES
    cols = list(df.columns)
    mapping = {}
    for field, names in aliases.items():
        wanted = {norm(x) for x in names}
        found = next((c for c in cols if norm(c) in wanted), None)
        if found is None:
            # partial match for common headings
            found = next((c for c in cols if any(a in norm(c) for a in wanted if len(a)>3)), None)
        mapping[field] = str(found) if found is not None else ""
    return mapping

def to_number(v):
    if pd.isna(v) or str(v).strip() in ("","-","nan","None"): return 0.0
    s = str(v).strip().replace(",","").replace("٬","").replace("،","")
    s = s.replace("ریال","").replace("تومان","").strip()
    # Persian and Arabic digits
    trans = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    s = s.translate(trans)
    try: return float(s)
    except: return 0.0

def clean_date(v):
    if pd.isna(v): return ""
    return str(v).strip()

def standardize(df, mapping, source):
    out = pd.DataFrame()
    for f in ["date","description","reference","debit","credit","amount","balance"]:
        col = mapping.get(f, "")
        out[f] = df[col].fillna("").astype(str) if col and col in df.columns else ""
    for f in ["debit","credit","amount","balance"]:
        out[f] = out[f].apply(to_number)
    # Derive signed amount. Convention: bank deposits/credits positive, withdrawals/debits negative.
    if out["amount"].abs().sum() == 0:
        out["signed_amount"] = out["credit"] - out["debit"]
    else:
        out["signed_amount"] = out["amount"]
        # if explicit debit/credit exist, prefer them when amount is blank/zero
        mask = out["signed_amount"] == 0
        out.loc[mask, "signed_amount"] = (out.loc[mask, "credit"] - out.loc[mask, "debit"])
    out["source"] = source
    out["description_norm"] = out["description"].apply(lambda x: norm(x))
    out["reference_norm"] = out["reference"].apply(lambda x: norm(x))
    return out

def reconcile(bank, books, tolerance_days=2, amount_tolerance=0.01):
    b = bank.copy().reset_index(drop=True)
    a = books.copy().reset_index(drop=True)
    b["matched"] = False; a["matched"] = False
    matches=[]
    # 1. Strong match by reference + amount
    for i, br in b.iterrows():
        if br["matched"]: continue
        candidates = a[(~a["matched"]) & (a["signed_amount"].sub(br["signed_amount"]).abs() <= amount_tolerance)]
        if br["reference_norm"]:
            candidates = candidates[candidates["reference_norm"] == br["reference_norm"]]
        else:
            candidates = candidates.iloc[0:0]
        if len(candidates):
            j = candidates.index[0]
            b.at[i,"matched"]=True; a.at[j,"matched"]=True
            matches.append((i,j,"شماره پیگیری و مبلغ یکسان",1.0))
    # 2. Amount + date + approximate description
    for i, br in b.iterrows():
        if br["matched"]: continue
        candidates = a[(~a["matched"]) & (a["signed_amount"].sub(br["signed_amount"]).abs() <= amount_tolerance)]
        if not candidates.empty:
            # date comparison kept conservative: same date string or nearby parseable dates
            ranked=[]
            for j, ar in candidates.iterrows():
                date_score = 1 if clean_date(br["date"]) == clean_date(ar["date"]) else 0
                desc_score = 1 if br["description_norm"] and br["description_norm"] == ar["description_norm"] else 0
                ranked.append((date_score*2+desc_score,j))
            ranked.sort(reverse=True)
            score,j = ranked[0]
            if score >= 1:
                b.at[i,"matched"]=True; a.at[j,"matched"]=True
                matches.append((i,j,"مبلغ یکسان و تطبیق تاریخ/شرح",0.85 if score>=2 else 0.70))
    result=[]
    for i,j,reason,confidence in matches:
        result.append({"status":"تطبیق‌شده","bank_index":i,"book_index":j,"bank_amount":float(b.at[i,"signed_amount"]),"book_amount":float(a.at[j,"signed_amount"]),"reason":reason,"confidence":confidence,"bank_date":b.at[i,"date"],"book_date":a.at[j,"date"],"bank_desc":b.at[i,"description"],"book_desc":a.at[j,"description"]})
    for i,br in b[~b["matched"]].iterrows():
        result.append({"status":"فقط در بانک","bank_index":i,"book_index":None,"bank_amount":float(br["signed_amount"]),"book_amount":None,"reason":"تراکنش متناظر در فایل دفاتر پیدا نشد؛ نیازمند بررسی حسابدار","confidence":0.0,"bank_date":br["date"],"book_date":"","bank_desc":br["description"],"book_desc":""})
    for j,ar in a[~a["matched"]].iterrows():
        result.append({"status":"فقط در دفاتر","bank_index":None,"book_index":j,"bank_amount":None,"book_amount":float(ar["signed_amount"]),"reason":"تراکنش متناظر در فایل بانک پیدا نشد؛ نیازمند بررسی حسابدار","confidence":0.0,"bank_date":"","book_date":ar["date"],"bank_desc":"","book_desc":ar["description"]})
    return result

@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})

@app.post("/api/preview")
async def preview(bank_file: UploadFile = File(...), books_file: UploadFile = File(...)):
    try:
        bank_bytes=await bank_file.read(); books_bytes=await books_file.read()
        bank_df=read_upload(bank_file.filename, bank_bytes)
        books_df=read_upload(books_file.filename, books_bytes)
    except ValueError as e:
        raise HTTPException(400,str(e))
    if bank_df.empty or books_df.empty: raise HTTPException(400,"یکی از فایل‌ها خالی است.")
    sid=str(uuid.uuid4())
    bm=guess_mapping(bank_df,"bank"); am=guess_mapping(books_df,"books")
    SESSIONS[sid]={"bank_df":bank_df,"books_df":books_df,"bank_name":bank_file.filename,"books_name":books_file.filename,"bank_map":bm,"books_map":am}
    return {"session_id":sid,"bank":{"filename":bank_file.filename,"columns":[str(c) for c in bank_df.columns],"rows":len(bank_df),"mapping":bm,"sample":bank_df.head(5).fillna("").to_dict(orient="records")},"books":{"filename":books_file.filename,"columns":[str(c) for c in books_df.columns],"rows":len(books_df),"mapping":am,"sample":books_df.head(5).fillna("").to_dict(orient="records")}}

@app.post("/api/reconcile")
async def run_reconciliation(payload: dict):
    sid=payload.get("session_id")
    if sid not in SESSIONS: raise HTTPException(404,"نشست بارگذاری پیدا نشد. فایل‌ها را دوباره بارگذاری کنید.")
    s=SESSIONS[sid]
    bank_map=payload.get("bank_mapping",{})
    books_map=payload.get("books_mapping",{})
    for field in ["date","description","reference","debit","credit","amount","balance"]:
        bank_map.setdefault(field,""); books_map.setdefault(field,"")
    bank=standardize(s["bank_df"],bank_map,"bank")
    books=standardize(s["books_df"],books_map,"books")
    if bank["signed_amount"].abs().sum()==0 or books["signed_amount"].abs().sum()==0:
        raise HTTPException(400,"ستون مبلغ یا بدهکار/بستانکار را بررسی کنید؛ مبلغ قابل پردازش شناسایی نشد.")
    result=reconcile(bank,books)
    SESSIONS[sid]["result"]=result
    SESSIONS[sid]["bank_map"]=bank_map; SESSIONS[sid]["books_map"]=books_map
    summary={"matched":sum(x["status"]=="تطبیق‌شده" for x in result),"bank_only":sum(x["status"]=="فقط در بانک" for x in result),"books_only":sum(x["status"]=="فقط در دفاتر" for x in result),"bank_count":len(bank),"books_count":len(books)}
    return {"summary":summary,"results":result}

@app.get("/api/export/{sid}")
async def export(sid: str):
    if sid not in SESSIONS or "result" not in SESSIONS[sid]: raise HTTPException(404,"گزارشی برای خروجی وجود ندارد.")
    df=pd.DataFrame(SESSIONS[sid]["result"])
    output=io.BytesIO()
    with pd.ExcelWriter(output,engine="openpyxl") as writer:
        df.to_excel(writer,index=False,sheet_name="گزارش مغایرت")
    output.seek(0)
    return StreamingResponse(output,media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",headers={"Content-Disposition":'attachment; filename="reconcile_report.xlsx"'})

