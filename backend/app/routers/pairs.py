from fastapi import APIRouter, Depends, HTTPException, Query
from app.auth_clerk import CurrentUser, get_current_user
from app.db import sb_delete, sb_insert, sb_patch, sb_select
from app.schemas import PairCreate, PairUpdate

router = APIRouter(prefix="/pairs", tags=["pairs"])


@router.get("")
async def list_or_search_pairs(
    q: str | None = Query(default=None, description="Search symbol"),
    user: CurrentUser = Depends(get_current_user),
):
    params = {"user_id": f"eq.{user.id}", "order": "symbol.asc"}
    if q and q.strip():
        params["symbol"] = f"ilike.*{q.strip().upper()}*"
    return await sb_select("pairs", params)


@router.post("", status_code=201)
async def create_or_upsert_pair(body: PairCreate, user: CurrentUser = Depends(get_current_user)):
    rows = await sb_insert(
        "pairs",
        {
            "user_id": user.id,
            "symbol": body.symbol.strip().upper(),
            "asset_class": body.asset_class,
            "pip_size": str(body.pip_size),
            "contract_size": str(body.contract_size),
            "is_active": body.is_active,
        },
        upsert=True,
        on_conflict="user_id,symbol",
    )
    return rows[0]


@router.patch("/{pair_id}")
async def update_pair(pair_id: str, body: PairUpdate, user: CurrentUser = Depends(get_current_user)):
    patch = {
        k: (str(v) if isinstance(v, (int, float)) is False and hasattr(v, "quantize") else v)
        for k, v in body.model_dump(exclude_none=True).items()
    }
    if "symbol" in patch:
        patch["symbol"] = patch["symbol"].strip().upper()
    rows = await sb_patch("pairs", {"id": f"eq.{pair_id}", "user_id": f"eq.{user.id}"}, patch)
    if not rows:
        raise HTTPException(status_code=404, detail="Pair not found")
    return rows[0]


@router.delete("/{pair_id}", status_code=204)
async def delete_pair(pair_id: str, user: CurrentUser = Depends(get_current_user)):
    await sb_delete("pairs", {"id": f"eq.{pair_id}", "user_id": f"eq.{user.id}"})