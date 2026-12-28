from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.core.config import ensure_user_in_db, get_current_clerk_user, supabase
from app.services.screenshot_storage import STORAGE_ROOT, save_screenshot_dedup

router = APIRouter(prefix="/attachments", tags=["attachments"])


@router.post("/upload")
async def upload_attachment(
    journal_entry_id: str = Form(...),
    stage: Literal["before", "after"] = Form(...),
    caption: str | None = Form(default=None),
    file: UploadFile = File(...),
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    uid = str(user["id"])

    entry_res = (
        supabase.table("journal_entries")
        .select("id,user_id,account_id,copy_stream_id,journal_kind")
        .eq("id", journal_entry_id)
        .eq("user_id", uid)
        .limit(1)
        .execute()
    )
    if not entry_res.data:
        raise HTTPException(status_code=404, detail="Journal entry not found")
    entry = entry_res.data[0]

    raw_bytes = await file.read()
    saved = save_screenshot_dedup(
        raw_bytes=raw_bytes,
        stage=stage,
        user_id=uid,
        entry_id=journal_entry_id,
        journal_kind=entry.get("journal_kind") or "SIGNAL",
        account_id=entry.get("account_id"),
        copy_stream_id=entry.get("copy_stream_id"),
    )

    existing = (
        supabase.table("journal_attachments")
        .select("*")
        .eq("journal_entry_id", journal_entry_id)
        .eq("user_id", uid)
        .eq("stage", stage)
        .eq("storage_path", saved["storage_path"])
        .limit(1)
        .execute()
    )
    if existing.data:
        return {"attachment": existing.data[0], **saved}

    row = {
        "journal_entry_id": journal_entry_id,
        "user_id": uid,
        "stage": stage,
        "storage_path": saved["storage_path"],
        "caption": caption,
    }
    ins = supabase.table("journal_attachments").insert(row).execute()
    if not ins.data:
        raise HTTPException(status_code=500, detail="Failed to save attachment metadata")

    flag_col = "has_before_image" if stage == "before" else "has_after_image"
    supabase.table("journal_entries").update({flag_col: True}).eq("id", journal_entry_id).eq("user_id", uid).execute()

    return {"attachment": ins.data[0], **saved}


@router.get("/{attachment_id}/file")
def get_attachment_file(
    attachment_id: str,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    uid = str(user["id"])

    res = (
        supabase.table("journal_attachments")
        .select("storage_path")
        .eq("id", attachment_id)
        .eq("user_id", uid)
        .limit(1)
        .execute()
    )
    if not res.data:
        raise HTTPException(status_code=404, detail="Attachment not found")

    rel_path = res.data[0]["storage_path"]
    abs_path = (STORAGE_ROOT / rel_path).resolve()
    if not str(abs_path).startswith(str(STORAGE_ROOT)) or not abs_path.is_file():
        raise HTTPException(status_code=404, detail="File missing on disk")
    return FileResponse(abs_path)