import hashlib
import os
import re
from io import BytesIO
from pathlib import Path

from fastapi import HTTPException

try:
    from PIL import Image, ImageOps
except ImportError:  # pragma: no cover
    Image = None
    ImageOps = None

STORAGE_ROOT = Path(os.getenv("SCREENSHOT_STORAGE_ROOT", "storage/screenshots")).resolve()
MAX_UPLOAD_BYTES = int(os.getenv("MAX_SCREENSHOT_BYTES", str(10 * 1024 * 1024)))
MAX_WIDTH = int(os.getenv("SCREENSHOT_MAX_WIDTH", "1600"))
WEBP_QUALITY = int(os.getenv("SCREENSHOT_WEBP_QUALITY", "82"))

_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


def _safe_segment(value: str, fallback: str = "unassigned") -> str:
    cleaned = (value or "").strip()
    if cleaned and _SAFE_ID.match(cleaned):
        return cleaned
    return fallback


def resolve_bucket_rel_dir(
    *,
    user_id: str,
    entry_id: str,
    journal_kind: str,
    account_id: str | None = None,
    copy_stream_id: str | None = None,
) -> Path:
    uid = _safe_segment(user_id, "unknown_user")
    eid = _safe_segment(entry_id, "unknown_entry")
    kind = (journal_kind or "SIGNAL").upper()

    if kind == "REAL" and account_id:
        acc = _safe_segment(account_id)
        return Path(uid) / "accounts" / acc / eid
    if copy_stream_id:
        stream = _safe_segment(copy_stream_id, "unassigned")
        return Path(uid) / "copy_trades" / stream / eid
    return Path(uid) / "signals" / eid


def _compress_image(raw_bytes: bytes) -> tuple[bytes, str]:
    if Image is None:
        return raw_bytes, "bin"

    try:
        with Image.open(BytesIO(raw_bytes)) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
            if img.width > MAX_WIDTH:
                ratio = MAX_WIDTH / float(img.width)
                new_h = max(1, int(round(img.height * ratio)))
                img = img.resize((MAX_WIDTH, new_h), Image.Resampling.LANCZOS)
            out = BytesIO()
            img.save(out, format="WEBP", quality=WEBP_QUALITY, method=4)
            return out.getvalue(), "webp"
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid image file: {exc}") from exc


def save_screenshot_dedup(
    *,
    raw_bytes: bytes,
    stage: str,
    user_id: str,
    entry_id: str,
    journal_kind: str,
    account_id: str | None = None,
    copy_stream_id: str | None = None,
) -> dict:
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Empty file")
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Screenshot exceeds size limit")

    stage_norm = stage.lower().strip()
    if stage_norm not in ("before", "after"):
        raise HTTPException(status_code=400, detail="stage must be 'before' or 'after'")

    compressed, ext = _compress_image(raw_bytes)
    digest = hashlib.sha256(compressed).hexdigest()
    short_hash = digest[:12]

    rel_dir = resolve_bucket_rel_dir(
        user_id=user_id,
        entry_id=entry_id,
        journal_kind=journal_kind,
        account_id=account_id,
        copy_stream_id=copy_stream_id,
    )
    rel_path = rel_dir / f"{stage_norm}_{short_hash}.{ext}"
    abs_path = (STORAGE_ROOT / rel_path).resolve()

    if not str(abs_path).startswith(str(STORAGE_ROOT)):
        raise HTTPException(status_code=400, detail="Invalid storage path")

    abs_path.parent.mkdir(parents=True, exist_ok=True)
    deduplicated = abs_path.exists()
    if not deduplicated:
        tmp_path = abs_path.with_suffix(f".{ext}.tmp")
        tmp_path.write_bytes(compressed)
        os.replace(tmp_path, abs_path)

    return {
        "storage_path": rel_path.as_posix(),
        "sha256": digest,
        "size_bytes": len(compressed),
        "deduplicated": deduplicated,
        "stage": stage_norm,
    }