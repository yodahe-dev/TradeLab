from typing import Any
from fastapi import APIRouter, Depends, HTTPException

from app.core.config import ensure_user_in_db, get_current_clerk_user, supabase
from app.schemas.journal import CalcInput, JournalCreate, JournalUpdate

router = APIRouter(tags=["journal"])


@router.post("/calc")
def calc_metrics(body: CalcInput):
    sl_pips = round(abs(body.entry - body.sl) * body.pip_scale, 2) if None not in (body.entry, body.sl) else None
    tp_pips = round(abs(body.tp - body.entry) * body.pip_scale, 2) if None not in (body.entry, body.tp) else None
    rr = body.rr
    if sl_pips and tp_pips and sl_pips > 0:
        rr = round(tp_pips / sl_pips, 4)
    target_amount = (
        round(body.risk_amount * rr, 2)
        if body.target_amount is None and rr is not None and body.risk_amount is not None
        else body.target_amount
    )
    return {"rr": rr, "sl_pips": sl_pips, "tp_pips": tp_pips, "target_amount": target_amount}


@router.get("/journal-entries")
def list_entries(
    journal_kind: str | None = None,
    execution_source: str | None = None,
    copy_stream_id: str | None = None,
    competition_id: str | None = None,
    trade_style: str | None = None,
    status: str | None = None,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    q = supabase.table("journal_entries").select("*").eq("user_id", user["id"])
    if journal_kind:
        q = q.eq("journal_kind", journal_kind.upper())
    if execution_source:
        q = q.eq("execution_source", execution_source.lower())
    if copy_stream_id:
        q = q.eq("copy_stream_id", copy_stream_id)
    if competition_id:
        q = q.eq("competition_id", competition_id)
    if trade_style:
        q = q.eq("trade_style", trade_style.lower())
    if status:
        q = q.eq("status", status.upper())
    res = q.order("opened_at", desc=True).execute()
    return {"items": res.data or []}


@router.post("/journal-entries")
def create_entry(body: JournalCreate, clerk_user: dict[str, Any] = Depends(get_current_clerk_user)):
    user = ensure_user_in_db(clerk_user)
    payload = body.model_dump(mode="json", exclude_none=True)
    payload["user_id"] = user["id"]
    payload["is_signal"] = True
    payload["is_real_trade"] = payload["journal_kind"] == "REAL"
    payload["result"] = payload["status"]

    if payload.get("is_finalized") and not payload.get("has_after_image"):
        raise HTTPException(status_code=400, detail="After screenshot is required to finalize an entry")

    res = supabase.table("journal_entries").insert(payload).execute()
    if not res.data:
        raise HTTPException(status_code=500, detail="Failed to create journal entry")
    return res.data[0]


@router.patch("/journal-entries/{entry_id}")
def update_entry(
    entry_id: str,
    body: JournalUpdate,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    payload = body.model_dump(mode="json", exclude_none=True)
    if "status" in payload:
        payload["result"] = payload["status"]

    if payload.get("is_finalized") is True:
        after_imgs = (
            supabase.table("journal_attachments")
            .select("id")
            .eq("journal_entry_id", entry_id)
            .eq("stage", "after")
            .limit(1)
            .execute()
        )
        if not after_imgs.data:
            raise HTTPException(status_code=400, detail="Upload an 'after' screenshot before finalizing")

    res = (
        supabase.table("journal_entries")
        .update(payload)
        .eq("id", entry_id)
        .eq("user_id", user["id"])
        .execute()
    )
    if not res.data:
        raise HTTPException(status_code=404, detail="Journal entry not found")
    return res.data[0]


@router.delete("/journal-entries/{entry_id}")
def delete_entry(entry_id: str, clerk_user: dict[str, Any] = Depends(get_current_clerk_user)):
    user = ensure_user_in_db(clerk_user)
    supabase.table("journal_entries").delete().eq("id", entry_id).eq("user_id", user["id"]).execute()
    return {"deleted": entry_id}