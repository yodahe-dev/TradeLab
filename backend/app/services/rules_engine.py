from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any


def _d(value: Any, default: str = "0") -> Decimal:
    if value is None or value == "":
        return Decimal(default)
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return Decimal(default)


def _q2(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _eval_custom_rule(rule: dict[str, Any], metrics: dict[str, Decimal]) -> tuple[str | None, str]:
    """
    Optional declarative rule format:
      {"title": "Max 2 trades/day", "is_enforced": true, "severity": "warn|breach",
       "metric": "trades_today", "op": "lte", "threshold": 2}
    Falls back to informational 'pass' if rule is free-text only.
    """
    title = str(rule.get("title") or "Custom Rule")
    metric_key = rule.get("metric")
    op = rule.get("op")
    threshold_raw = rule.get("threshold")

    if not metric_key or not op or threshold_raw is None:
        return "info", f"Logged rule: {title}"

    if metric_key not in metrics:
        return "info", f"Skipped rule ({title}): unknown metric '{metric_key}'"

    actual = metrics[metric_key]
    target = _d(threshold_raw)

    ops = {
        "lt": actual < target,
        "lte": actual <= target,
        "gt": actual > target,
        "gte": actual >= target,
        "eq": actual == target,
    }
    passed = ops.get(str(op), True)
    if passed:
        return "pass", f"Rule passed: {title}"

    severity = str(rule.get("severity") or "warn").lower()
    return ("breach" if severity == "breach" else "warn"), f"Rule violated: {title} ({actual} {op} {target})"


def evaluate_trade_rules(
    account: dict[str, Any] | None,
    rules: list[dict[str, Any]],
    *,
    is_real_trade: bool,
    pnl_amount: Decimal | float | str,
    daily_loss_after: Decimal | float | str,
    max_dd_used_after: Decimal | float | str,
    trade_profit_total: Decimal | float | str,
    largest_single_win: Decimal | float | str,
    competition_id: str | None = None,
    trades_today: int = 0,
    warn_ratio: Decimal = Decimal("0.80"),
) -> dict[str, Any]:
    kept: list[str] = []
    warnings: list[str] = []
    broken: list[str] = []
    breach_reasons: list[str] = []
    actions: list[str] = []

    if not account:
        return {
            "status": "pass",
            "kept": kept,
            "warnings": warnings,
            "broken": broken,
            "should_breach": False,
            "breach_reasons": breach_reasons,
            "actions": actions,
            "metrics": {},
        }

    # Non-real signals / skipped copy trades should not breach a real/prop account
    if not is_real_trade:
        return {
            "status": "pass",
            "kept": ["Non-real trade: account breach rules not applied"],
            "warnings": warnings,
            "broken": broken,
            "should_breach": False,
            "breach_reasons": breach_reasons,
            "actions": actions,
            "metrics": {},
        }

    category = str(account.get("category") or "real_cash").lower()
    already_breached = bool(account.get("is_breached"))
    is_strict_prop = category in ("prop_firm", "competition") or bool(competition_id)

    pnl = _d(pnl_amount)
    daily_loss = abs(_d(daily_loss_after))
    max_dd_used = abs(_d(max_dd_used_after))
    profit_total = max(_d(trade_profit_total), Decimal("0"))
    largest_win = max(_d(largest_single_win), Decimal("0"))

    daily_risk = max(_d(account.get("risk_per_day_amount")), Decimal("0"))
    daily_target = max(_d(account.get("target_per_day_amount")), Decimal("0"))
    daily_dd_limit = max(_d(account.get("daily_drawdown_amount")), Decimal("0"))
    max_dd_limit = max(_d(account.get("max_drawdown_amount")), Decimal("0"))
    consistency_on = bool(account.get("consistency_enabled"))
    consistency_cap = _d(account.get("consistency_max_pct"), "30")

    should_breach = False

    if already_breached:
        warnings.append("Account is already marked breached")
        actions.append("BLOCK_NEW_REAL_TRADES")

    # 1. Daily risk cap + soft warning + auto lock
    if daily_risk > 0:
        if daily_loss > daily_risk:
            msg = f"Daily risk exceeded ({_q2(daily_loss)} > {_q2(daily_risk)})"
            broken.append(msg)
            actions.append("LOCK_TRADING_FOR_DAY")
        else:
            kept.append("Within daily risk cap")
            if daily_loss >= daily_risk * warn_ratio:
                warnings.append(f"Approaching daily risk cap ({_q2(daily_loss)} / {_q2(daily_risk)})")

    # 2. Daily profit target (informational + optional lock suggestion)
    if daily_target > 0 and pnl >= daily_target:
        kept.append("Daily profit target reached")
        actions.append("CONSIDER_DAILY_STOP")

    # 3. Consistency rule + required profit buffer to dilute
    consistency_pct: Decimal | None = None
    if consistency_on and profit_total > 0 and largest_win > 0 and consistency_cap > 0:
        consistency_pct = (largest_win / profit_total) * Decimal("100")
        if consistency_pct > consistency_cap:
            msg = f"Consistency rule exceeded ({consistency_pct:.1f}% > {consistency_cap}%)"
            broken.append(msg)
            warnings.append(msg)
            actions.append("FLAG_CONSISTENCY_REVIEW")
        else:
            kept.append("Consistency rule satisfied")
            if consistency_pct >= consistency_cap * warn_ratio:
                warnings.append(f"Consistency near cap ({consistency_pct:.1f}% / {consistency_cap}%)")

    # 4. Custom declarative/CRUD rules
    eval_metrics = {
        "pnl_amount": pnl,
        "daily_loss_after": daily_loss,
        "max_dd_used_after": max_dd_used,
        "trade_profit_total": profit_total,
        "largest_single_win": largest_win,
        "trades_today": Decimal(str(trades_today)),
    }
    for rule in rules:
        if not rule.get("is_enforced", True):
            continue
        outcome, message = _eval_custom_rule(rule, eval_metrics)
        if outcome == "breach":
            broken.append(message)
            breach_reasons.append(message)
            if is_strict_prop:
                should_breach = True
        elif outcome == "warn":
            warnings.append(message)
        else:
            kept.append(message)

    # 5. Hard drawdown breaches for prop/competition accounts
    if is_strict_prop:
        if daily_dd_limit > 0:
            if daily_loss > daily_dd_limit:
                msg = f"Daily drawdown exceeded ({_q2(daily_loss)} > {_q2(daily_dd_limit)})"
                broken.append(msg)
                breach_reasons.append(msg)
                should_breach = True
            elif daily_loss >= daily_dd_limit * warn_ratio:
                warnings.append(f"Daily drawdown warning ({_q2(daily_loss)} / {_q2(daily_dd_limit)})")

        if max_dd_limit > 0:
            if max_dd_used > max_dd_limit:
                msg = f"Max drawdown exceeded ({_q2(max_dd_used)} > {_q2(max_dd_limit)})"
                broken.append(msg)
                breach_reasons.append(msg)
                should_breach = True
            elif max_dd_used >= max_dd_limit * warn_ratio:
                warnings.append(f"Max drawdown warning ({_q2(max_dd_used)} / {_q2(max_dd_limit)})")

    if should_breach:
        actions.extend(["MARK_ACCOUNT_BREACHED", "BLOCK_NEW_REAL_TRADES"])

    # Deduplicate actions while preserving order
    actions = list(dict.fromkeys(actions))

    if should_breach or broken:
        status = "breach" if should_breach else "violation"
    elif warnings:
        status = "warn"
    else:
        status = "pass"

    return {
        "status": status,
        "kept": kept,
        "warnings": warnings,
        "broken": broken,
        "should_breach": should_breach,
        "breach_reasons": breach_reasons,
        "actions": actions,
        "metrics": {
            "daily_loss_used": str(_q2(daily_loss)),
            "max_dd_used": str(_q2(max_dd_used)),
            "consistency_pct": f"{consistency_pct:.2f}" if consistency_pct is not None else None,
        },
    }