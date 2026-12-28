from typing import Any
from fastapi import APIRouter, Depends, HTTPException

from app.core.config import ensure_user_in_db, get_current_clerk_user, supabase
from app.schemas.journal import AccountCreate, AccountUpdate

router = APIRouter(prefix="/accounts", tags=["accounts"])


@router.get("")
def list_accounts(clerk_user: dict[str, Any] = Depends(get_current_clerk_user)):
    user = ensure_user_in_db(clerk_user)
    res = (
        supabase.table("trading_accounts")
        .select("*")
        .eq("user_id", user["id"])
        .order("name")
        .execute()
    )
    return {"items": res.data or []}


@router.post("")
def create_account(body: AccountCreate, clerk_user: dict[str, Any] = Depends(get_current_clerk_user)):
    user = ensure_user_in_db(clerk_user)
    payload = body.model_dump()
    payload["user_id"] = user["id"]
    payload["peak_balance"] = payload["balance"]
    res = supabase.table("trading_accounts").insert(payload).execute()
    if not res.data:
        raise HTTPException(status_code=500, detail="Failed to create account")
    return res.data[0]


@router.patch("/{account_id}")
def update_account(
    account_id: str,
    body: AccountUpdate,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    payload = body.model_dump(exclude_none=True)
    res = (
        supabase.table("trading_accounts")
        .update(payload)
        .eq("id", account_id)
        .eq("user_id", user["id"])
        .execute()
    )
    if not res.data:
        raise HTTPException(status_code=404, detail="Account not found")
    return res.data[0]


@router.delete("/{account_id}")
def delete_account(account_id: str, clerk_user: dict[str, Any] = Depends(get_current_clerk_user)):
    user = ensure_user_in_db(clerk_user)
    supabase.table("trading_accounts").delete().eq("id", account_id).eq("user_id", user["id"]).execute()
    return {"deleted": account_id}