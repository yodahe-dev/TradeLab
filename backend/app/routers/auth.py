from typing import Any
from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel

from app.core.config import ensure_user_in_db, get_current_clerk_user, supabase

router = APIRouter(prefix="/auth", tags=["auth"])


class SyncUserRequest(BaseModel):
    email: str | None = None
    full_name: str | None = None
    avatar_url: str | None = None
    source: str = "web"


@router.get("/me")
def auth_me(
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
    x_client_source: str | None = Header(default="web"),
):
    user = ensure_user_in_db(clerk_user)
    return {"ok": True, "user": user, "source": x_client_source}


@router.post("/sync")
def auth_sync(
    body: SyncUserRequest,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    updates = {
        k: v
        for k, v in {
            "email": body.email,
            "full_name": body.full_name,
            "avatar_url": body.avatar_url,
        }.items()
        if v
    }
    if updates:
        res = supabase.table("users").update(updates).eq("id", user["id"]).execute()
        if res.data:
            user = res.data[0]
    return {"ok": True, "user": user, "source": body.source}