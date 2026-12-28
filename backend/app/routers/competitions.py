from typing import Any
from fastapi import APIRouter, Depends, HTTPException

from app.core.config import ensure_user_in_db, get_current_clerk_user, supabase
from app.schemas.journal import CompetitionCreate, CompetitionUpdate

router = APIRouter(prefix="/competitions", tags=["competitions"])


@router.get("")
def list_competitions(clerk_user: dict[str, Any] = Depends(get_current_clerk_user)):
    user = ensure_user_in_db(clerk_user)
    res = (
        supabase.table("competitions")
        .select("*")
        .eq("owner_user_id", user["id"])
        .order("created_at", desc=True)
        .execute()
    )
    return {"items": res.data or []}


@router.post("")
def create_competition(
    body: CompetitionCreate,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    payload = body.model_dump(mode="json")
    payload["owner_user_id"] = user["id"]
    res = supabase.table("competitions").insert(payload).execute()
    if not res.data:
        raise HTTPException(status_code=500, detail="Failed to create competition")
    return res.data[0]


@router.patch("/{competition_id}")
def update_competition(
    competition_id: str,
    body: CompetitionUpdate,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    payload = body.model_dump(mode="json", exclude_none=True)
    res = (
        supabase.table("competitions")
        .update(payload)
        .eq("id", competition_id)
        .eq("owner_user_id", user["id"])
        .execute()
    )
    if not res.data:
        raise HTTPException(status_code=404, detail="Competition not found")
    return res.data[0]


@router.delete("/{competition_id}")
def delete_competition(
    competition_id: str,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    supabase.table("competitions").delete().eq("id", competition_id).eq("owner_user_id", user["id"]).execute()
    return {"deleted": competition_id}