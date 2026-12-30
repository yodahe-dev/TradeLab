import time
from typing import Any
import httpx
from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.config import ensure_user_in_db, execute_with_retry, get_current_clerk_user, supabase
from app.schemas.journal import PairCreate, PairUpdate

router = APIRouter(prefix="/pairs", tags=["pairs"])


def _clean_symbol(raw: str) -> str:
    sym = "".join(ch for ch in (raw or "").strip().upper() if ch.isalnum())
    if not sym:
        raise HTTPException(status_code=400, detail="Invalid symbol")
    return sym


def _fetch_user_pairs(user_id: str) -> list[dict[str, Any]]:
    res = execute_with_retry(
        supabase.table("pairs")
        .select("*")
        .eq("user_id", user_id)
        .order("symbol")
    )
    rows = res.data or []
    for row in rows:
        if row.get("symbol"):
            row["symbol"] = _clean_symbol(str(row["symbol"]))
    return rows


def _find_existing_pair(user_id: str, symbol: str) -> dict[str, Any] | None:
    target = _clean_symbol(symbol)
    rows = _fetch_user_pairs(user_id)
    for row in rows:
        if _clean_symbol(str(row.get("symbol", ""))) == target:
            return row
    return None


@router.get("")
def list_pairs(
    q: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=100, ge=1, le=500),
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    rows = _fetch_user_pairs(user["id"])

    if q and q.strip():
        needle = "".join(ch for ch in q.strip().upper() if ch.isalnum())
        if needle:
            starts = [r for r in rows if str(r.get("symbol", "")).startswith(needle)]
            contains = [
                r for r in rows if needle in str(r.get("symbol", "")) and r not in starts
            ]
            rows = starts + contains

    sliced = rows[:limit]
    return {"items": sliced, "total": len(rows)}


@router.post("")
def create_pair(body: PairCreate, clerk_user: dict[str, Any] = Depends(get_current_clerk_user)):
    user = ensure_user_in_db(clerk_user)
    symbol = _clean_symbol(body.symbol)

    existing = _find_existing_pair(user["id"], symbol)
    if existing:
        return existing

    payload = body.model_dump()
    payload["user_id"] = user["id"]
    payload["symbol"] = symbol
    res = execute_with_retry(supabase.table("pairs").insert(payload))
    if not res.data:
        raise HTTPException(status_code=500, detail="Failed to create pair")
    return res.data[0]


@router.post("/ensure")
def ensure_pair(body: PairCreate, clerk_user: dict[str, Any] = Depends(get_current_clerk_user)):
    user = ensure_user_in_db(clerk_user)
    symbol = _clean_symbol(body.symbol)

    existing = _find_existing_pair(user["id"], symbol)
    if existing:
        pair, created = existing, False
    else:
        res = execute_with_retry(
            supabase.table("pairs").insert(
                {
                    "user_id": user["id"],
                    "symbol": symbol,
                    "asset_class": body.asset_class or "forex",
                }
            )
        )
        if not res.data:
            raise HTTPException(status_code=500, detail="Failed to ensure pair")
        pair, created = res.data[0], True

    items = _fetch_user_pairs(user["id"])
    return {"created": created, "pair": pair, "items": items}


@router.patch("/{pair_id}")
def update_pair(
    pair_id: str,
    body: PairUpdate,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    payload = body.model_dump(exclude_none=True)
    if "symbol" in payload:
        symbol = _clean_symbol(payload["symbol"])
        payload["symbol"] = symbol
        rows = _fetch_user_pairs(user["id"])
        for r in rows:
            if str(r.get("id")) != str(pair_id) and _clean_symbol(str(r.get("symbol", ""))) == symbol:
                raise HTTPException(status_code=409, detail="Pair symbol already exists")

    res = execute_with_retry(
        supabase.table("pairs")
        .update(payload)
        .eq("id", pair_id)
        .eq("user_id", user["id"])
    )
    if not res.data:
        raise HTTPException(status_code=404, detail="Pair not found")
    return res.data[0]


@router.delete("/{pair_id}")
def delete_pair(pair_id: str, clerk_user: dict[str, Any] = Depends(get_current_clerk_user)):
    user = ensure_user_in_db(clerk_user)
    execute_with_retry(supabase.table("pairs").delete().eq("id", pair_id).eq("user_id", user["id"]))
    return {"deleted": pair_id}