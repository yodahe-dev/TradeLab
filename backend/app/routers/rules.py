from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict

from app.core.config import (
    ensure_user_in_db,
    execute_with_retry,
    get_current_clerk_user,
    supabase,
)
from app.core.rules_engine_v2 import evaluate_rules_v2, resolve_effective_rules

router = APIRouter(prefix="/rules", tags=["rules"])


class RuleSetCreate(BaseModel):
    model_config = ConfigDict(extra="allow")

    name: str
    scope: Literal["general", "prop_firm", "competition", "custom"] = "custom"
    description: str | None = None
    is_active: bool = True


class TradingRuleCreate(BaseModel):
    model_config = ConfigDict(extra="allow")

    rule_set_id: str | None = None
    competition_id: str | None = None
    pair_id: str | None = None
    title: str
    rule_type: str
    severity: Literal["SOFT", "MID", "HARD"] = "SOFT"
    unit: Literal["pct", "usd", "rr", "count", "minutes", "bool"] = "usd"
    threshold_value: float | None = None
    period_reset: Literal["none", "daily", "weekly", "monthly"] = "none"
    news_buffer_minutes: int = 0
    allow_override_on_mid: bool = True
    config_json: dict[str, Any] = {}
    is_enabled: bool = True


class AccountRuleSetLinkUpdate(BaseModel):
    rule_set_id: str
    enabled: bool = True


class AccountRuleOverrideUpsert(BaseModel):
    rule_id: str
    enabled: bool = True
    override_severity: Literal["SOFT", "MID", "HARD"] | None = None
    override_threshold: float | None = None
    override_news_buffer_minutes: int | None = None
    override_config_json: dict[str, Any] | None = None


class EvaluateRulesRequest(BaseModel):
    account_id: str
    pair_id: str
    competition_id: str | None = None
    journal_kind: Literal["SIGNAL", "REAL"] = "SIGNAL"
    entry_price: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    planned_rr: float | None = None
    sl_money_snapshot: float = 0.0
    is_news_trade: bool = False
    opened_at: str | None = None
    upcoming_news_times: list[str] | None = None


def _rows(res: Any) -> list[dict[str, Any]]:
    data = getattr(res, "data", None)
    return data if isinstance(data, list) else []


def _get_owned_account(account_id: str, user_id: str) -> dict[str, Any]:
    res = execute_with_retry(
        supabase.table("trading_accounts")
        .select("*")
        .eq("id", account_id)
        .eq("user_id", user_id)
        .limit(1)
    )
    rows = _rows(res)
    if not rows:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")
    return rows[0]


@router.get("/sets")
def list_rule_sets(clerk_user: dict[str, Any] = Depends(get_current_clerk_user)):
    user = ensure_user_in_db(clerk_user)
    res = execute_with_retry(
        supabase.table("rule_sets").select("*").eq("user_id", user["id"]).order("created_at")
    )
    return {"items": _rows(res)}


@router.post("/sets", status_code=status.HTTP_201_CREATED)
def create_rule_set(
    payload: RuleSetCreate,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    row = {**payload.model_dump(), "user_id": user["id"]}
    res = execute_with_retry(supabase.table("rule_sets").insert(row))
    items = _rows(res)
    return {"item": items[0] if items else row}


@router.get("/items")
def list_rules(clerk_user: dict[str, Any] = Depends(get_current_clerk_user)):
    user = ensure_user_in_db(clerk_user)
    res = execute_with_retry(
        supabase.table("trading_rules")
        .select("*")
        .eq("user_id", user["id"])
        .order("created_at")
    )
    return {"items": _rows(res)}


@router.post("/items", status_code=status.HTTP_201_CREATED)
def create_rule(
    payload: TradingRuleCreate,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    row = {**payload.model_dump(), "user_id": user["id"]}
    res = execute_with_retry(supabase.table("trading_rules").insert(row))
    items = _rows(res)
    return {"item": items[0] if items else row}


@router.get("/accounts/{account_id}/matrix")
def get_account_rule_matrix(
    account_id: str,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    _get_owned_account(account_id, user["id"])

    sets = _rows(
        execute_with_retry(
            supabase.table("rule_sets").select("*").eq("user_id", user["id"])
        )
    )
    rules = _rows(
        execute_with_retry(
            supabase.table("trading_rules").select("*").eq("user_id", user["id"])
        )
    )
    links = _rows(
        execute_with_retry(
            supabase.table("account_rule_set_links")
            .select("*")
            .eq("account_id", account_id)
        )
    )
    overrides = _rows(
        execute_with_retry(
            supabase.table("account_rule_overrides")
            .select("*")
            .eq("account_id", account_id)
        )
    )
    return {
        "rule_sets": sets,
        "rules": rules,
        "links": links,
        "overrides": overrides,
    }


@router.put("/accounts/{account_id}/set-link")
def set_account_rule_set_link(
    account_id: str,
    payload: AccountRuleSetLinkUpdate,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    _get_owned_account(account_id, user["id"])

    row = {
        "account_id": account_id,
        "rule_set_id": payload.rule_set_id,
        "enabled": payload.enabled,
    }
    res = execute_with_retry(
        supabase.table("account_rule_set_links").upsert(
            row, on_conflict="account_id,rule_set_id"
        )
    )
    items = _rows(res)
    return {"item": items[0] if items else row}


@router.put("/accounts/{account_id}/override")
def upsert_account_rule_override(
    account_id: str,
    payload: AccountRuleOverrideUpsert,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    _get_owned_account(account_id, user["id"])

    row = {"account_id": account_id, **payload.model_dump()}
    res = execute_with_retry(
        supabase.table("account_rule_overrides").upsert(
            row, on_conflict="account_id,rule_id"
        )
    )
    items = _rows(res)
    return {"item": items[0] if items else row}


@router.post("/evaluate")
def evaluate_rules_endpoint(
    payload: EvaluateRulesRequest,
    clerk_user: dict[str, Any] = Depends(get_current_clerk_user),
):
    user = ensure_user_in_db(clerk_user)
    account = _get_owned_account(payload.account_id, user["id"])

    rules = _rows(
        execute_with_retry(
            supabase.table("trading_rules").select("*").eq("user_id", user["id"])
        )
    )
    links = _rows(
        execute_with_retry(
            supabase.table("account_rule_set_links")
            .select("*")
            .eq("account_id", payload.account_id)
        )
    )
    overrides = _rows(
        execute_with_retry(
            supabase.table("account_rule_overrides")
            .select("*")
            .eq("account_id", payload.account_id)
        )
    )
    state_rows = _rows(
        execute_with_retry(
            supabase.table("account_rule_state")
            .select("*")
            .eq("account_id", payload.account_id)
            .limit(1)
        )
    )

    enabled_set_ids = {
        str(lnk["rule_set_id"]) for lnk in links if lnk.get("enabled") is not False
    }
    overrides_by_rule_id = {str(ov["rule_id"]): ov for ov in overrides}
    effective = resolve_effective_rules(
        rules=rules,
        enabled_set_ids=enabled_set_ids,
        overrides_by_rule_id=overrides_by_rule_id,
        competition_id=payload.competition_id,
    )

    return evaluate_rules_v2(
        entry=payload.model_dump(),
        account=account,
        effective_rules=effective,
        rule_state=state_rows[0] if state_rows else None,
        upcoming_news_times=payload.upcoming_news_times,
    )