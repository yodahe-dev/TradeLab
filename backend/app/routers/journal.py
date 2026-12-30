from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict

from app.core.config import (
    ensure_user_in_db,
    execute_with_retry,
    get_current_clerk_user,
    supabase,
)
from app.core.rr import compute_rr_fields
from app.core.rules_engine_v2 import evaluate_rules_v2, resolve_effective_rules

router = APIRouter(prefix="/journal-entries", tags=["journal-entries"])

ALLOWED_STATUSES = {"WAITING", "WIN", "LOSS", "BE", "SL", "MANUAL_CLOSE"}
FINALIZED_STATUSES = {"WIN", "LOSS", "BE", "SL", "MANUAL_CLOSE"}

# Columns that actually exist in public.journal_entries
ALLOWED_DB_COLUMNS = {
    "user_id",
    "pair_id",
    "account_id",
    "competition_id",
    "copy_stream_id",
    "setup_group_id",
    "journal_kind",
    "is_signal",
    "is_real_trade",
    "executed_on_real_account",
    "execution_source",
    "trade_style",
    "side",
    "status",
    "result",
    "lot_size",
    "entry_price",
    "stop_loss",
    "take_profit",
    "planned_rr",
    "realized_rr",
    "sl_money_snapshot",
    "tp_money_snapshot",
    "manual_pnl_provided",
    "pnl_amount",
    "opened_at",
    "closed_at",
    "swing_entry_date",
    "swing_target_date",
    "swing_notes",
    "has_before_image",
    "has_after_image",
    "is_finalized",
    "notes",
}


class JournalEntryCreate(BaseModel):
    model_config = ConfigDict(extra="allow")

    pair_id: str
    account_id: str | None = None
    account_ids: list[str] | None = None
    competition_id: str | None = None
    copy_stream_id: str | None = None
    setup_group_id: str | None = None
    journal_kind: Literal["SIGNAL", "REAL"] = "SIGNAL"
    execution_source: str = "own"
    trade_style: Literal["scalp", "day", "swing"] = "scalp"
    side: Literal["BUY", "SELL"] = "BUY"
    status: str = "WAITING"
    result: str | None = None
    lot_size: float | None = None
    entry_price: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    planned_rr: float | None = None
    realized_rr: float | None = None
    sl_money_snapshot: float | None = None
    tp_money_snapshot: float | None = None
    manual_pnl_provided: bool = False
    pnl_amount: float = 0.0
    is_news_trade: bool = False
    override_mid_reason: str | None = None
    opened_at: str | None = None
    closed_at: str | None = None
    swing_entry_date: str | None = None
    swing_target_date: str | None = None
    swing_notes: str | None = None
    has_before_image: bool = False
    has_after_image: bool = False
    is_finalized: bool = False
    notes: str | None = None


class JournalEntryUpdate(BaseModel):
    model_config = ConfigDict(extra="allow")

    account_id: str | None = None
    account_ids: list[str] | None = None
    competition_id: str | None = None
    copy_stream_id: str | None = None
    journal_kind: Literal["SIGNAL", "REAL"] | None = None
    execution_source: str | None = None
    trade_style: Literal["scalp", "day", "swing"] | None = None
    side: Literal["BUY", "SELL"] | None = None
    status: str | None = None
    result: str | None = None
    lot_size: float | None = None
    entry_price: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    planned_rr: float | None = None
    realized_rr: float | None = None
    sl_money_snapshot: float | None = None
    tp_money_snapshot: float | None = None
    manual_pnl_provided: bool | None = None
    pnl_amount: float | None = None
    is_news_trade: bool | None = None
    override_mid_reason: str | None = None
    opened_at: str | None = None
    closed_at: str | None = None
    swing_entry_date: str | None = None
    swing_target_date: str | None = None
    swing_notes: str | None = None
    has_before_image: bool | None = None
    has_after_image: bool | None = None
    is_finalized: bool | None = None
    notes: str | None = None


def _normalize_status(raw_status: str | None, raw_result: str | None = None) -> str:
    candidate = (raw_status or raw_result or "WAITING").strip().upper()
    mapping = {
        "BREAKEVEN": "BE",
        "LOSE": "LOSS",
        "MANUAL": "MANUAL_CLOSE",
        "OPEN": "WAITING",
    }
    normalized = mapping.get(candidate, candidate)
    if normalized not in ALLOWED_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unsupported status: {candidate}",
        )
    return normalized


def _extract_rows(res: Any) -> list[dict[str, Any]]:
    data = getattr(res, "data", None)
    if isinstance(data, list):
        return data
    return []


def _get_owned_entry(entry_id: str, user_id: str) -> dict[str, Any]:
    res = execute_with_retry(
        supabase.table("journal_entries")
        .select("*")
        .eq("id", entry_id)
        .eq("user_id", user_id)
        .limit(1)
    )
    rows = _extract_rows(res)
    if not rows:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Journal entry not found")
    return rows[0]


def _normalize_account_ids(data: dict[str, Any]) -> list[str]:
    raw_ids = data.get("account_ids")
    ids: list[str] = []
    if isinstance(raw_ids, list):
        for acc_id in raw_ids:
            if isinstance(acc_id, str) and acc_id.strip() and acc_id.strip() not in ids:
                ids.append(acc_id.strip())
    single = data.get("account_id")
    if isinstance(single, str) and single.strip() and single.strip() not in ids:
        ids.insert(0, single.strip())
    return ids


def _validate_entry_rules(data: dict[str, Any], journal_kind: str, account_ids: list[str]) -> None:
    missing_levels = [
        name
        for name in ("entry_price", "stop_loss", "take_profit")
        if data.get(name) is None
    ]
    if missing_levels:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Missing required price levels before saving: {', '.join(missing_levels)}",
        )


def _evaluate_account_rules(
    *,
    user_id: str,
    account_id: str,
    entry_data: dict[str, Any],
    override_mid_reason: str | None,
) -> dict[str, Any]:
    acc_rows = _extract_rows(
        execute_with_retry(
            supabase.table("trading_accounts")
            .select("*")
            .eq("id", account_id)
            .eq("user_id", user_id)
            .limit(1)
        )
    )
    if not acc_rows:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Selected trading account not found",
        )
    account = acc_rows[0]

    all_rules = _extract_rows(
        execute_with_retry(
            supabase.table("trading_rules").select("*").eq("user_id", user_id)
        )
    )
    links = _extract_rows(
        execute_with_retry(
            supabase.table("account_rule_set_links")
            .select("*")
            .eq("account_id", account_id)
        )
    )
    overrides = _extract_rows(
        execute_with_retry(
            supabase.table("account_rule_overrides")
            .select("*")
            .eq("account_id", account_id)
        )
    )
    state_rows = _extract_rows(
        execute_with_retry(
            supabase.table("account_rule_state")
            .select("*")
            .eq("account_id", account_id)
            .limit(1)
        )
    )

    enabled_set_ids = {
        str(lnk["rule_set_id"]) for lnk in links if lnk.get("enabled") is not False
    }
    overrides_by_rule_id = {str(ov["rule_id"]): ov for ov in overrides}
    effective = resolve_effective_rules(
        rules=all_rules,
        enabled_set_ids=enabled_set_ids,
        overrides_by_rule_id=overrides_by_rule_id,
        competition_id=entry_data.get("competition_id"),
    )

    verdict = evaluate_rules_v2(
        entry=entry_data,
        account=account,
        effective_rules=effective,
        rule_state=state_rows[0] if state_rows else None,
    )

    if verdict["account_breached"]:
        reason = verdict["hard_breaches"][0]["reason"]
        execute_with_retry(
            supabase.table("trading_accounts")
            .update({"is_breached": True, "breach_reason": reason})
            .eq("id", account_id)
            .eq("user_id", user_id)
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "Hard rule breach detected",
                "rule_verdict": verdict,
            },
        )

    unoverridden_mid = [
        b for b in verdict["mid_blocks"] if not b.get("allow_override")
    ]
    if unoverridden_mid or (verdict["mid_blocks"] and not (override_mid_reason or "").strip()):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "MID rule confirmation required before saving",
                "rule_verdict": verdict,
            },
        )

    return verdict


@router.get("")
def list_journal_entries(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    status_filter: str | None = Query(default=None, alias="status"),
    journal_kind: str | None = Query(default=None),
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    query = (
        supabase.table("journal_entries")
        .select("*")
        .eq("user_id", user["id"])
        .order("opened_at", desc=True)
        .range(offset, offset + limit - 1)
    )
    if status_filter:
        query = query.eq("status", _normalize_status(status_filter))
    if journal_kind:
        query = query.eq("journal_kind", journal_kind.upper())

    res = execute_with_retry(query)
    items = _extract_rows(res)
    return {"items": items, "count": len(items)}


@router.get("/{entry_id}")
def get_journal_entry(
    entry_id: str,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    row = _get_owned_entry(entry_id, user["id"])
    return {"item": row, "id": row["id"]}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_journal_entry(
    payload: JournalEntryCreate,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    base_data = payload.model_dump(exclude_none=False)

    normalized_status = _normalize_status(base_data.get("status"), base_data.get("result"))
    journal_kind = str(base_data.get("journal_kind") or "SIGNAL").upper()
    is_real = journal_kind == "REAL"
    account_ids = _normalize_account_ids(base_data)

    _validate_entry_rules(base_data, journal_kind, account_ids)

    rule_verdicts: dict[str, Any] = {}
    if is_real and account_ids:
        for acc_id in account_ids:
            rule_verdicts[acc_id] = _evaluate_account_rules(
                user_id=user["id"],
                account_id=acc_id,
                entry_data=base_data,
                override_mid_reason=base_data.get("override_mid_reason"),
            )

    target_accounts = account_ids if (is_real and account_ids) else [None]
    created_rows: list[dict[str, Any]] = []

    for acc_id in target_accounts:
        row_data = dict(base_data)
        row_data.pop("account_ids", None)
        row_data.pop("override_mid_reason", None)
        row_data.pop("is_news_trade", None)
        row_data.pop("aspect_ratio", None)
        row_data["user_id"] = user["id"]
        row_data["account_id"] = acc_id
        row_data["journal_kind"] = journal_kind
        row_data["is_signal"] = True
        row_data["is_real_trade"] = is_real
        row_data["executed_on_real_account"] = is_real and bool(acc_id)
        row_data["status"] = normalized_status
        row_data["result"] = normalized_status
        row_data["sl_money_snapshot"] = float(row_data.get("sl_money_snapshot") or 0.0)
        row_data["tp_money_snapshot"] = float(row_data.get("tp_money_snapshot") or 0.0)
        row_data["pnl_amount"] = float(row_data.get("pnl_amount") or 0.0) if is_real else 0.0

        if normalized_status == "WAITING":
            row_data["closed_at"] = None
            row_data["is_finalized"] = False
        elif row_data.get("has_after_image"):
            row_data["is_finalized"] = True

        if not row_data.get("setup_group_id"):
            row_data.pop("setup_group_id", None)

        row_data = compute_rr_fields(row_data)

        # Drop any extra keys not present in the DB table (e.g. aspect_ratio)
        insert_payload = {k: v for k, v in row_data.items() if k in ALLOWED_DB_COLUMNS}

        try:
            res = execute_with_retry(supabase.table("journal_entries").insert(insert_payload))
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Failed to create journal entry: {exc}",
            ) from exc

        rows = _extract_rows(res)
        created_rows.append(rows[0] if rows else insert_payload)

    primary = created_rows[0]
    return {
        "id": primary.get("id"),
        "data": primary,
        "item": primary,
        "items": created_rows,
        "count": len(created_rows),
        "rule_verdicts": rule_verdicts,
    }


@router.patch("/{entry_id}")
def update_journal_entry(
    entry_id: str,
    payload: JournalEntryUpdate,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    existing = _get_owned_entry(entry_id, user["id"])

    updates = payload.model_dump(exclude_unset=True)
    updates.pop("account_ids", None)
    override_mid_reason = updates.pop("override_mid_reason", None)
    updates.pop("is_news_trade", None)
    updates.pop("aspect_ratio", None)
    if not updates:
        return {"id": existing["id"], "data": existing, "item": existing}

    merged = {**existing, **updates}

    if "status" in updates or "result" in updates:
        normalized_status = _normalize_status(updates.get("status"), updates.get("result"))
        merged["status"] = normalized_status
        merged["result"] = normalized_status
        if normalized_status == "WAITING":
            merged["closed_at"] = None
            merged["is_finalized"] = False
        elif merged.get("has_after_image") and normalized_status in FINALIZED_STATUSES:
            merged["is_finalized"] = True

    kind = str(merged.get("journal_kind") or "SIGNAL").upper()
    if "journal_kind" in updates:
        merged["journal_kind"] = kind
        merged["is_real_trade"] = kind == "REAL"
        merged["executed_on_real_account"] = kind == "REAL" and bool(merged.get("account_id"))
        if kind != "REAL":
            merged["pnl_amount"] = 0.0

    account_ids = _normalize_account_ids(merged)
    _validate_entry_rules(merged, kind, account_ids)

    rule_verdict: dict[str, Any] | None = None
    if kind == "REAL" and account_ids:
        rule_verdict = _evaluate_account_rules(
            user_id=user["id"],
            account_id=account_ids[0],
            entry_data=merged,
            override_mid_reason=override_mid_reason,
        )

    merged = compute_rr_fields(merged)

    patch_payload = {k: merged[k] for k in ALLOWED_DB_COLUMNS if k in merged and k != "user_id"}

    try:
        res = execute_with_retry(
            supabase.table("journal_entries")
            .update(patch_payload)
            .eq("id", entry_id)
            .eq("user_id", user["id"])
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Failed to update journal entry: {exc}",
        ) from exc

    rows = _extract_rows(res)
    row = rows[0] if rows else merged
    return {"id": row.get("id"), "data": row, "item": row, "rule_verdict": rule_verdict}


@router.delete("/{entry_id}")
def delete_journal_entry(
    entry_id: str,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    _get_owned_entry(entry_id, user["id"])

    try:
        execute_with_retry(
            supabase.table("journal_entries")
            .delete()
            .eq("id", entry_id)
            .eq("user_id", user["id"])
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Failed to delete journal entry: {exc}",
        ) from exc

    return {"deleted": True, "id": entry_id}