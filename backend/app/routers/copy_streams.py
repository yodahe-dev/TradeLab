from typing import Any
from fastapi import APIRouter, Depends, HTTPException

from app.core.config import ensure_user_in_db, get_current_clerk_user, supabase
from app.schemas.journal import CopyStreamCreate, CopyStreamUpdate

router = APIRouter(prefix="/copy-streams", tags=["copy-streams"])


@router.get("")
def list_copy_streams(clerk_user: dict[str, Any] = Depends(get_current_clerk_user)):
    user = ensure_user_in_db(clerk_user)
    res = (
        supabase.table("copy_trade_streams")
        .select("*")
        .eq("user_id", user["id"])
        .order("provider_name")
        .execute()
    )
    return {"items": res.data or []}


@router.post("")
def create_copy_stream(
    body: CopyStreamCreate,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    payload = body.model_dump()
    payload["user_id"] = user["id"]
    res = supabase.table("copy_trade_streams").insert(payload).execute()
    if not res.data:
        raise HTTPException(status_code=500, detail="Failed to create copy stream")
    return res.data[0]


@router.patch("/{stream_id}")
def update_copy_stream(
    stream_id: str,
    body: CopyStreamUpdate,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    payload = body.model_dump(exclude_none=True)
    res = (
        supabase.table("copy_trade_streams")
        .update(payload)
        .eq("id", stream_id)
        .eq("user_id", user["id"])
        .execute()
    )
    if not res.data:
        raise HTTPException(status_code=404, detail="Copy stream not found")
    return res.data[0]


@router.delete("/{stream_id}")
def delete_copy_stream(
    stream_id: str,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    supabase.table("copy_trade_streams").delete().eq("id", stream_id).eq("user_id", user["id"]).execute()
    return {"deleted": stream_id}