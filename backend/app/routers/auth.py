from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel

from app.core.config import (
    ensure_user_in_db,
    execute_with_retry,
    get_current_clerk_user,
    supabase,
)

router = APIRouter(prefix="/auth", tags=["auth"])


class AuthSyncRequest(BaseModel):
    email: str | None = None
    full_name: str | None = None
    avatar_url: str | None = None
    source: str | None = "web"


def _clean_user_payload(row: dict[str, Any], fallback: AuthSyncRequest | None = None) -> dict[str, Any]:
    return {
        "id": row.get("id"),
        "clerk_user_id": row.get("clerk_user_id"),
        "email": row.get("email") or (fallback.email if fallback else None),
        "full_name": row.get("full_name") or (fallback.full_name if fallback else None),
        "avatar_url": row.get("avatar_url") or (fallback.avatar_url if fallback else None),
    }


@router.get("/me")
def auth_me(clerk_user: dict[str, Any] = Depends(get_current_clerk_user)):
    user = ensure_user_in_db(clerk_user)
    return {"user": _clean_user_payload(user)}


@router.post("/sync")
def auth_sync(
    payload: AuthSyncRequest,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
    x_client_source: str | None = Header(default=None),
):
    current = ensure_user_in_db(clerk_user)
    user_id = current["id"]

    updates: dict[str, Any] = {}
    if payload.email and payload.email != current.get("email"):
        updates["email"] = payload.email
    if payload.full_name and payload.full_name != current.get("full_name"):
        updates["full_name"] = payload.full_name
    if payload.avatar_url and payload.avatar_url != current.get("avatar_url"):
        updates["avatar_url"] = payload.avatar_url

    if not updates:
        return {"user": _clean_user_payload(current, payload)}

    try:
        res = execute_with_retry(
            supabase.table("users").update(updates).eq("id", user_id)
        )
        row = (res.data or [current])[0]
    except Exception as exc:
        if x_client_source == "extension":
            return {"user": _clean_user_payload(current, payload), "degraded": True}
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Profile sync retry failed: {exc}",
        ) from exc

    return {"user": _clean_user_payload(row, payload)}