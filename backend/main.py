import os
from typing import Any

import jwt
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from pydantic import BaseModel, Field
from supabase import Client, create_client

load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL", "")
SUPABASE_SECRET_KEY = os.getenv("SUPABASE_SECRET_KEY", "")
SUPABASE_JWKS_URL = os.getenv("SUPABASE_JWKS_URL", "")
CLERK_JWKS_URL = os.getenv("CLERK_JWKS_URL", SUPABASE_JWKS_URL)

if not SUPABASE_URL or not SUPABASE_SECRET_KEY:
    raise RuntimeError("Missing SUPABASE_URL or SUPABASE_SECRET_KEY in .env")

supabase: Client = create_client(SUPABASE_URL, SUPABASE_SECRET_KEY)

ALLOWED_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]
EXTENSION_ORIGIN_REGEX = r"^chrome-extension://.*$"

app = FastAPI(title="Shadow Edge CRUD API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_origin_regex=EXTENSION_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def handle_options_preflight(request: Request, call_next):
    if request.method == "OPTIONS":
        origin = request.headers.get("origin", "")
        headers: dict[str, str] = {
            "Access-Control-Allow-Methods": "GET, POST, PUT, PATCH, DELETE, OPTIONS",
            "Access-Control-Allow-Headers": request.headers.get(
                "access-control-request-headers",
                "Authorization, Content-Type, X-Client-Source",
            ),
            "Access-Control-Max-Age": "86400",
        }
        if origin in ALLOWED_ORIGINS or origin.startswith("chrome-extension://"):
            headers["Access-Control-Allow-Origin"] = origin
            headers["Access-Control-Allow-Credentials"] = "true"
            headers["Vary"] = "Origin"
        return Response(status_code=204, headers=headers)
    return await call_next(request)


bearer_scheme = HTTPBearer(auto_error=False)
_jwks_client: PyJWKClient | None = None


def _get_jwks_client() -> PyJWKClient:
    global _jwks_client
    if not CLERK_JWKS_URL:
        raise HTTPException(
            status_code=500,
            detail="Missing CLERK_JWKS_URL / SUPABASE_JWKS_URL in .env",
        )
    if _jwks_client is None:
        _jwks_client = PyJWKClient(CLERK_JWKS_URL)
    return _jwks_client


def get_current_clerk_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict[str, Any]:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    token = credentials.credentials
    try:
        signing_key = _get_jwks_client().get_signing_key_from_jwt(token)
        payload = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256", "ES256"],
            options={"verify_aud": False},
        )
    except Exception as exc:
        print(f"[auth] JWT verify failed: {exc}")
        raise HTTPException(status_code=401, detail=f"Invalid Clerk token: {exc}") from exc

    if not payload.get("sub"):
        raise HTTPException(status_code=401, detail="Token missing sub claim")
    return payload


# ---------- Auth / Sync Schemas ----------
class SyncUserRequest(BaseModel):
    email: str | None = None
    full_name: str | None = None
    avatar_url: str | None = None
    source: str = "web"


def _ensure_user_in_db(
    clerk_user_id: str,
    email: str | None = None,
    full_name: str | None = None,
    avatar_url: str | None = None,
) -> dict[str, Any]:
    existing = (
        supabase.table("users")
        .select("*")
        .eq("clerk_user_id", clerk_user_id)
        .limit(1)
        .execute()
    )
    if existing.data:
        return existing.data[0]

    payload: dict[str, Any] = {"clerk_user_id": clerk_user_id}
    if email:
        payload["email"] = email
    if full_name:
        payload["full_name"] = full_name
    if avatar_url:
        payload["avatar_url"] = avatar_url

    res = supabase.table("users").insert(payload).execute()
    if not res.data:
        raise HTTPException(status_code=500, detail="Failed to insert user into public.users")
    return res.data[0]


class PairEnsureRequest(BaseModel):
    symbol: str
    pip_scale: float | None = None
    asset_class: str = "other"


@app.get("/pairs")
def list_user_pairs(clerk_user: dict[str, Any] = Depends(get_current_clerk_user)):
    user = _ensure_user_in_db(clerk_user_id=clerk_user["sub"])
    res = (
        supabase.table("pairs")
        .select("*")
        .eq("user_id", user["id"])
        .order("symbol")
        .execute()
    )
    return {"items": res.data or []}


@app.post("/pairs/ensure")
def ensure_user_pair(
    body: PairEnsureRequest,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    symbol = "".join(ch for ch in body.symbol.upper() if ch.isalnum())
    if not symbol:
        raise HTTPException(status_code=400, detail="Invalid symbol")

    user = _ensure_user_in_db(clerk_user_id=clerk_user["sub"])

    existing = (
        supabase.table("pairs")
        .select("*")
        .eq("user_id", user["id"])
        .eq("symbol", symbol)
        .limit(1)
        .execute()
    )
    if existing.data:
        pair = existing.data[0]
        created = False
    else:
        payload: dict[str, Any] = {
            "user_id": user["id"],
            "symbol": symbol,
            "asset_class": body.asset_class,
        }
        if body.pip_scale is not None:
            payload["pip_scale"] = body.pip_scale
        res = supabase.table("pairs").insert(payload).execute()
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to insert pair into public.pairs")
        pair = res.data[0]
        created = True

    all_pairs = (
        supabase.table("pairs")
        .select("*")
        .eq("user_id", user["id"])
        .order("symbol")
        .execute()
    )
    return {"created": created, "pair": pair, "items": all_pairs.data or []}


@app.get("/auth/me")
def auth_me(
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
    x_client_source: str | None = Header(default="web"),
):
    clerk_user_id = clerk_user["sub"]
    user = _ensure_user_in_db(
        clerk_user_id=clerk_user_id,
        email=clerk_user.get("email"),
        full_name=clerk_user.get("name") or clerk_user.get("full_name"),
        avatar_url=clerk_user.get("picture") or clerk_user.get("avatar_url"),
    )
    return {"ok": True, "user": user, "source": x_client_source}


@app.post("/auth/sync")
def auth_sync(
    body: SyncUserRequest,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    clerk_user_id = clerk_user["sub"]
    user = _ensure_user_in_db(
        clerk_user_id=clerk_user_id,
        email=body.email or clerk_user.get("email"),
        full_name=body.full_name or clerk_user.get("name"),
        avatar_url=body.avatar_url or clerk_user.get("picture"),
    )
    return {"ok": True, "user": user, "source": body.source}


# ---------- CRUD Schemas ----------
class InstrumentCreate(BaseModel):
    symbol: str
    asset_class: str = "other"
    pip_scale: float = 10000
    is_active: bool = True
    user_id: str | None = None


class InstrumentUpdate(BaseModel):
    symbol: str | None = None
    asset_class: str | None = None
    pip_scale: float | None = None
    is_active: bool | None = None


class AccountCreate(BaseModel):
    name: str
    account_type: str = "custom"
    currency: str = "USD"
    is_archived: bool = False
    user_id: str | None = None


class AccountUpdate(BaseModel):
    name: str | None = None
    account_type: str | None = None
    currency: str | None = None
    is_archived: bool | None = None


class SetupCreate(BaseModel):
    instrument_id: str
    queue_policy: str = "fifo"
    trading_style: str = "scalping"
    direction: str | None = None
    entry_price: float | None = None
    stop_loss_price: float | None = None
    take_profit_price: float | None = None
    rr_raw: str | None = None
    rr_target: float | None = None
    opened_at: str | None = None
    closed_at: str | None = None
    duration_minutes: int | None = None
    session_code: str | None = None
    notes: str | None = None
    user_id: str | None = None


class SetupUpdate(BaseModel):
    queue_policy: str | None = None
    trading_style: str | None = None
    direction: str | None = None
    entry_price: float | None = None
    stop_loss_price: float | None = None
    take_profit_price: float | None = None
    rr_raw: str | None = None
    rr_target: float | None = None
    opened_at: str | None = None
    closed_at: str | None = None
    duration_minutes: int | None = None
    session_code: str | None = None
    notes: str | None = None


class JournalEntryCreate(BaseModel):
    setup_id: str
    entry_mode: str = Field(pattern="^(real|shadow_edge)$")
    outcome: str | None = None
    close_reason: str | None = None
    rr_realized: float | None = None
    sl_pips: float | None = None
    tp_pips: float | None = None
    risk_amount: float | None = None
    target_amount: float | None = None
    lot_size: float | None = None
    pnl_amount: float | None = None
    moved_to_be: bool = False
    be_price: float | None = None
    be_amount: float | None = None
    after_be_outcome: str | None = None
    followed_rules: str | None = None
    emotion_before: str | None = None
    execution_mistake: str | None = None
    reminder_hours: float = 4
    account_ids: list[str] = []
    user_id: str | None = None


class JournalEntryUpdate(BaseModel):
    outcome: str | None = None
    close_reason: str | None = None
    rr_realized: float | None = None
    sl_pips: float | None = None
    tp_pips: float | None = None
    risk_amount: float | None = None
    target_amount: float | None = None
    lot_size: float | None = None
    pnl_amount: float | None = None
    moved_to_be: bool | None = None
    be_price: float | None = None
    be_amount: float | None = None
    after_be_outcome: str | None = None
    followed_rules: str | None = None
    emotion_before: str | None = None
    execution_mistake: str | None = None
    account_ids: list[str] | None = None


class AttachmentCreate(BaseModel):
    setup_id: str
    stage: str = "entry"
    storage_path: str
    local_filename: str | None = None
    github_sha: str | None = None
    user_id: str | None = None


class CalcInput(BaseModel):
    entry: float | None = None
    sl: float | None = None
    tp: float | None = None
    pip_scale: float = 10000
    rr: float | None = None
    risk_amount: float | None = None
    target_amount: float | None = None


# ---------- Calc ----------
@app.post("/calc")
def calc_metrics(body: CalcInput):
    rr = body.rr
    sl_pips = None
    tp_pips = None
    if body.entry is not None and body.sl is not None:
        sl_dist = abs(body.entry - body.sl)
        sl_pips = round(sl_dist * body.pip_scale, 2)
    else:
        sl_dist = None

    if body.entry is not None and body.tp is not None:
        tp_dist = abs(body.tp - body.entry)
        tp_pips = round(tp_dist * body.pip_scale, 2)
    else:
        tp_dist = None

    if sl_dist and tp_dist and sl_dist > 0:
        rr = round(tp_dist / sl_dist, 4)

    target_amount = body.target_amount
    if rr is not None and body.risk_amount is not None and target_amount is None:
        target_amount = round(body.risk_amount * rr, 2)

    return {
        "rr": rr,
        "sl_pips": sl_pips,
        "tp_pips": tp_pips,
        "target_amount": target_amount,
    }


# ---------- Instruments CRUD ----------
@app.get("/instruments")
def list_instruments():
    res = supabase.table("instruments").select("*").order("symbol").execute()
    return {"items": res.data or []}


@app.post("/instruments")
def create_instrument(body: InstrumentCreate):
    payload = body.model_dump(exclude_none=True)
    payload["symbol"] = "".join(ch for ch in payload["symbol"].upper() if ch.isalnum())
    if not payload["symbol"]:
        raise HTTPException(status_code=400, detail="Invalid symbol")
    res = supabase.table("instruments").insert(payload).execute()
    if not res.data:
        raise HTTPException(status_code=500, detail="Failed to create instrument")
    return res.data[0]


@app.patch("/instruments/{item_id}")
def update_instrument(item_id: str, body: InstrumentUpdate):
    payload = body.model_dump(exclude_none=True)
    if "symbol" in payload:
        payload["symbol"] = "".join(ch for ch in payload["symbol"].upper() if ch.isalnum())
    res = supabase.table("instruments").update(payload).eq("id", item_id).execute()
    if not res.data:
        raise HTTPException(status_code=404, detail="Instrument not found")
    return res.data[0]


@app.delete("/instruments/{item_id}")
def delete_instrument(item_id: str):
    supabase.table("instruments").delete().eq("id", item_id).execute()
    return {"deleted": item_id}


# ---------- Accounts CRUD ----------
@app.get("/accounts")
def list_accounts():
    res = supabase.table("trading_accounts").select("*").order("name").execute()
    return {"items": res.data or []}


@app.post("/accounts")
def create_account(body: AccountCreate):
    res = supabase.table("trading_accounts").insert(body.model_dump(exclude_none=True)).execute()
    if not res.data:
        raise HTTPException(status_code=500, detail="Failed to create account")
    return res.data[0]


@app.patch("/accounts/{item_id}")
def update_account(item_id: str, body: AccountUpdate):
    payload = body.model_dump(exclude_none=True)
    res = supabase.table("trading_accounts").update(payload).eq("id", item_id).execute()
    if not res.data:
        raise HTTPException(status_code=404, detail="Account not found")
    return res.data[0]


@app.delete("/accounts/{item_id}")
def delete_account(item_id: str):
    supabase.table("trading_accounts").delete().eq("id", item_id).execute()
    return {"deleted": item_id}


# ---------- Trade Setups CRUD ----------
@app.get("/setups")
def list_setups():
    res = supabase.table("trade_setups").select("*").order("created_at", desc=True).execute()
    return {"items": res.data or []}


@app.post("/setups")
def create_setup(body: SetupCreate):
    res = supabase.table("trade_setups").insert(body.model_dump(exclude_none=True)).execute()
    if not res.data:
        raise HTTPException(status_code=500, detail="Failed to create setup")
    return res.data[0]


@app.patch("/setups/{item_id}")
def update_setup(item_id: str, body: SetupUpdate):
    payload = body.model_dump(exclude_none=True)
    res = supabase.table("trade_setups").update(payload).eq("id", item_id).execute()
    if not res.data:
        raise HTTPException(status_code=404, detail="Setup not found")
    return res.data[0]


@app.delete("/setups/{item_id}")
def delete_setup(item_id: str):
    supabase.table("trade_setups").delete().eq("id", item_id).execute()
    return {"deleted": item_id}


# ---------- Journal Entries CRUD ----------
@app.get("/journal-entries")
def list_entries(setup_id: str | None = None, entry_mode: str | None = None):
    q = supabase.table("journal_entries").select("*")
    if setup_id:
        q = q.eq("setup_id", setup_id)
    if entry_mode:
        q = q.eq("entry_mode", entry_mode)
    res = q.order("created_at", desc=True).execute()
    return {"items": res.data or []}


@app.post("/journal-entries")
def create_entry(body: JournalEntryCreate):
    data = body.model_dump(exclude_none=True)
    account_ids = data.pop("account_ids", [])
    res = supabase.table("journal_entries").insert(data).execute()
    if not res.data:
        raise HTTPException(status_code=500, detail="Failed to create journal entry")
    entry = res.data[0]
    if account_ids:
        rows = [{"journal_entry_id": entry["id"], "account_id": aid} for aid in account_ids]
        supabase.table("journal_entry_accounts").insert(rows).execute()
    return entry


@app.patch("/journal-entries/{item_id}")
def update_entry(item_id: str, body: JournalEntryUpdate):
    data = body.model_dump(exclude_none=True)
    account_ids = data.pop("account_ids", None)
    res = supabase.table("journal_entries").update(data).eq("id", item_id).execute()
    if not res.data:
        raise HTTPException(status_code=404, detail="Journal entry not found")
    if account_ids is not None:
        supabase.table("journal_entry_accounts").delete().eq("journal_entry_id", item_id).execute()
        if account_ids:
            rows = [{"journal_entry_id": item_id, "account_id": aid} for aid in account_ids]
            supabase.table("journal_entry_accounts").insert(rows).execute()
    return res.data[0]


@app.delete("/journal-entries/{item_id}")
def delete_entry(item_id: str):
    supabase.table("journal_entries").delete().eq("id", item_id).execute()
    return {"deleted": item_id}


# ---------- Attachments CRUD ----------
@app.get("/attachments")
def list_attachments(setup_id: str | None = None):
    q = supabase.table("trade_attachments").select("*")
    if setup_id:
        q = q.eq("setup_id", setup_id)
    res = q.order("created_at", desc=True).execute()
    return {"items": res.data or []}


@app.post("/attachments")
def create_attachment(body: AttachmentCreate):
    res = supabase.table("trade_attachments").insert(body.model_dump(exclude_none=True)).execute()
    if not res.data:
        raise HTTPException(status_code=500, detail="Failed to create attachment")
    return res.data[0]


@app.delete("/attachments/{item_id}")
def delete_attachment(item_id: str):
    supabase.table("trade_attachments").delete().eq("id", item_id).execute()
    return {"deleted": item_id}