from typing import Any
from fastapi import APIRouter, Depends

from app.core.config import ensure_user_in_db, get_current_clerk_user, supabase

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/signal-vs-real")
def signal_vs_real(clerk_user: dict[str, Any] = Depends(get_current_clerk_user)):
    user = ensure_user_in_db(clerk_user)
    res = (
        supabase.table("v_signal_vs_real_analytics")
        .select("*")
        .eq("user_id", user["id"])
        .execute()
    )
    return {"items": res.data or []}