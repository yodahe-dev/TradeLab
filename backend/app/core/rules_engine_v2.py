from datetime import datetime, timezone
from typing import Any


def _parse_dt(val: str | None) -> datetime | None:
    if not val:
        return None
    try:
        dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def resolve_effective_rules(
    *,
    rules: list[dict[str, Any]],
    enabled_set_ids: set[str],
    overrides_by_rule_id: dict[str, dict[str, Any]],
    competition_id: str | None = None,
) -> list[dict[str, Any]]:
    effective: list[dict[str, Any]] = []
    for r in rules:
        if r.get("is_enabled") is False:
            continue
        rid = str(r["id"])
        ov = overrides_by_rule_id.get(rid) or {}
        if ov.get("enabled") is False:
            continue

        in_scope = (
            (r.get("rule_set_id") and str(r["rule_set_id"]) in enabled_set_ids)
            or (competition_id and r.get("competition_id") == competition_id)
            or (rid in overrides_by_rule_id and ov.get("enabled") is True)
        )
        if not in_scope:
            continue

        merged = dict(r)
        if ov.get("override_severity"):
            merged["severity"] = str(ov["override_severity"]).upper()
        if ov.get("override_threshold") is not None:
            merged["threshold_value"] = float(ov["override_threshold"])
        if ov.get("override_news_buffer_minutes") is not None:
            merged["news_buffer_minutes"] = int(ov["override_news_buffer_minutes"])
        if isinstance(ov.get("override_config_json"), dict):
            merged["config_json"] = {**(r.get("config_json") or {}), **ov["override_config_json"]}
        effective.append(merged)
    return effective


def evaluate_rules_v2(
    *,
    entry: dict[str, Any],
    account: dict[str, Any],
    effective_rules: list[dict[str, Any]],
    rule_state: dict[str, Any] | None = None,
    pair_pnl_period: float = 0.0,
    upcoming_news_times: list[str] | None = None,
) -> dict[str, Any]:
    st = rule_state or {}
    now = _parse_dt(entry.get("opened_at")) or datetime.now(timezone.utc)
    balance = max(float(account.get("balance") or account.get("initial_balance") or 0.0), 1.0)
    pair_id = str(entry.get("pair_id") or "")
    sl_money = abs(float(entry.get("sl_money_snapshot") or 0.0))
    planned_rr = entry.get("planned_rr")

    daily_pnl = float(st.get("daily_pnl") or 0.0)
    weekly_pnl = float(st.get("weekly_pnl") or 0.0)
    monthly_pnl = float(st.get("monthly_pnl") or 0.0)
    total_pnl = float(account.get("balance") or 0.0) - float(account.get("initial_balance") or 0.0)

    news_dts = [d for t in (upcoming_news_times or []) if (d := _parse_dt(t)) is not None]

    soft_warnings: list[dict[str, Any]] = []
    mid_blocks: list[dict[str, Any]] = []
    hard_breaches: list[dict[str, Any]] = []
    targets_hit: list[dict[str, Any]] = []

    def _to_amount(threshold: float, unit: str) -> float:
        return (balance * threshold / 100.0) if unit == "pct" else threshold

    for rule in effective_rules:
        rtype = rule["rule_type"]
        sev = str(rule.get("severity") or "SOFT").upper()
        unit = rule.get("unit") or "usd"
        thresh = rule.get("threshold_value")
        violated = False
        reason = ""

        if rtype in ("daily_loss", "weekly_loss", "monthly_loss", "total_loss") and thresh is not None:
            period_pnl = {
                "daily_loss": daily_pnl,
                "weekly_loss": weekly_pnl,
                "monthly_loss": monthly_pnl,
                "total_loss": total_pnl,
            }[rtype]
            cap = _to_amount(float(thresh), unit)
            projected_loss = abs(min(0.0, period_pnl)) + sl_money
            if projected_loss > cap:
                violated = True
                reason = f"{rtype} projected {projected_loss:.2f} > limit {cap:.2f}"

        elif rtype in ("daily_target", "weekly_target", "monthly_target") and thresh is not None:
            period_pnl = {
                "daily_target": daily_pnl,
                "weekly_target": weekly_pnl,
                "monthly_target": monthly_pnl,
            }[rtype]
            goal = _to_amount(float(thresh), unit)
            if period_pnl >= goal:
                targets_hit.append({"rule_id": rule["id"], "title": rule["title"], "type": rtype})

        elif rtype == "max_trades_day" and thresh is not None:
            if int(st.get("trades_today") or 0) + 1 > int(thresh):
                violated = True
                reason = f"Daily trade count exceeds {int(thresh)}"

        elif rtype == "max_pair_trades_day" and thresh is not None:
            if rule.get("pair_id") and str(rule["pair_id"]) != pair_id:
                continue
            pair_counts = st.get("pair_trades_today") or {}
            if int(pair_counts.get(pair_id, 0)) + 1 > int(thresh):
                violated = True
                reason = f"Pair trade count for today exceeds {int(thresh)}"

        elif rtype in ("cooldown_after_loss_mins", "pair_cooldown_after_loss_mins") and thresh is not None:
            if rtype == "pair_cooldown_after_loss_mins":
                if rule.get("pair_id") and str(rule["pair_id"]) != pair_id:
                    continue
                last_loss = _parse_dt((st.get("last_pair_loss_at") or {}).get(pair_id))
            else:
                last_loss = _parse_dt(st.get("last_loss_at"))
            if last_loss:
                elapsed_mins = (now - last_loss).total_seconds() / 60.0
                if elapsed_mins < float(thresh):
                    violated = True
                    reason = f"Cooldown active: {elapsed_mins:.1f}m / {float(thresh):.0f}m elapsed"

        elif rtype == "consecutive_losses_lock" and thresh is not None:
            if int(st.get("consecutive_losses") or 0) >= int(thresh):
                violated = True
                reason = f"{int(thresh)} consecutive losses reached"

        elif rtype == "min_rr" and thresh is not None and planned_rr is not None:
            if float(planned_rr) < float(thresh):
                violated = True
                reason = f"R:R {float(planned_rr):.2f} < min {float(thresh):.2f}"

        elif rtype == "no_news":
            buf = int(rule.get("news_buffer_minutes") or 0)
            hit = bool(entry.get("is_news_trade"))
            if not hit and buf > 0:
                hit = any(abs((now - d).total_seconds()) / 60.0 <= buf for d in news_dts)
            if hit:
                violated = True
                reason = f"Inside no-news window ({buf}m)"

        if violated:
            item = {
                "rule_id": rule["id"],
                "title": rule["title"],
                "rule_type": rtype,
                "severity": sev,
                "allow_override": bool(rule.get("allow_override_on_mid", sev != "HARD")),
                "reason": reason,
                "pair_period_pnl": pair_pnl_period,
            }
            if sev == "HARD":
                hard_breaches.append(item)
            elif sev == "MID":
                mid_blocks.append(item)
            else:
                soft_warnings.append(item)

    return {
        "account_breached": len(hard_breaches) > 0,
        "requires_confirmation": len(mid_blocks) > 0 and len(hard_breaches) == 0,
        "blocked": len(hard_breaches) > 0 or len(mid_blocks) > 0,
        "hard_breaches": hard_breaches,
        "mid_blocks": mid_blocks,
        "soft_warnings": soft_warnings,
        "targets_hit": targets_hit,
    }