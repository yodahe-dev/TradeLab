from typing import Any
from fastapi import APIRouter, Depends, HTTPException

from app.core.config import ensure_user_in_db, get_current_clerk_user, supabase
from app.schemas.journal import PairCreate, PairUpdate

router = APIRouter(prefix="/pairs", tags=["pairs"])


def _clean_symbol(raw: str) -> str:
    sym = "".join(ch for ch in raw.upper() if ch.isalnum())
    if not sym:
        raise HTTPException(status_code=400, detail="Invalid symbol")
    return sym


@router.get("")
def list_pairs(clerk_user: dict[str, Any] = Depends(get_current_clerk_user)):
    user = ensure_user_in_db(clerk_user)
    res = supabase.table("pairs").select("*").eq("user_id", user["id"]).order("symbol").execute()
    return {"items": res.data or []}


@router.post("")
def create_pair(body: PairCreate, clerk_user: dict[str, Any] = Depends(get_current_clerk_user)):
    user = ensure_user_in_db(clerk_user)
    payload = body.model_dump()
    payload["user_id"] = user["id"]
    payload["symbol"] = _clean_symbol(payload["symbol"])
    res = supabase.table("pairs").insert(payload).execute()
    if not res.data:
        raise HTTPException(status_code=500, detail="Failed to create pair")
    return res.data[0]


@router.post("/ensure")
def ensure_pair(body: PairCreate, clerk_user: dict[str, Any] = Depends(get_current_clerk_user)):
    user = ensure_user_in_db(clerk_user)
    symbol = _clean_symbol(body.symbol)
    existing = (
        supabase.table("pairs")
        .select("*")
        .eq("user_id", user["id"])
        .eq("symbol", symbol)
        .limit(1)
        .execute()
    )
    if existing.data:
        pair, created = existing.data[0], False
    else:
        res = (
            supabase.table("pairs")
            .insert({"user_id": user["id"], "symbol": symbol, "asset_class": body.asset_class})
            .execute()
        )
        pair, created = res.data[0], True

    items = supabase.table("pairs").select("*").eq("user_id", user["id"]).order("symbol").execute()
    return {"created": created, "pair": pair, "items": items.data or []}


@router.patch("/{pair_id}")
def update_pair(
    pair_id: str,
    body: PairUpdate,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    payload = body.model_dump(exclude_none=True)
    if "symbol" in payload:
        payload["symbol"] = _clean_symbol(payload["symbol"])
    res = (
        supabase.table("pairs")
        .update(payload)
        .eq("id", pair_id)
        .eq("user_id", user["id"])
        .execute()
    )
    if not res.data:
        raise HTTPException(status_code=404, detail="Pair not found")
    return res.data[0]


@router.delete("/{pair_id}")
def delete_pair(pair_id: str, clerk_user: dict[str, Any] = Depends(get_current_clerk_user)):
    user = ensure_user_in_db(clerk_user)
    supabase.table("pairs").delete().eq("id", pair_id).eq("user_id", user["id"]).execute()
    return {"deleted": pair_id}