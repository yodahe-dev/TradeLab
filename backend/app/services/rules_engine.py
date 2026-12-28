from decimal import Decimal


def evaluate_trade_rules(
    account: dict | None,
    rules: list[dict],
    is_real_trade: bool,
    pnl_amount: Decimal,
    daily_loss_after: Decimal,
    max_dd_used_after: Decimal,
    trade_profit_total: Decimal,
    largest_single_win: Decimal,
) -> dict:
    kept: list[str] = []
    broken: list[str] = []
    should_breach = False
    breach_reasons: list[str] = []

    if not account:
        return {"kept": kept, "broken": broken, "should_breach": False, "breach_reasons": []}

    category = account.get("category", "real_cash")
    is_strict_prop = is_real_trade and category in ("prop_firm", "competition")

    daily_risk = Decimal(str(account.get("risk_per_day_amount") or 0))
    daily_target = Decimal(str(account.get("target_per_day_amount") or 0))
    daily_dd_limit = Decimal(str(account.get("daily_drawdown_amount") or 0))
    max_dd_limit = Decimal(str(account.get("max_drawdown_amount") or 0))
    consistency_on = bool(account.get("consistency_enabled"))
    consistency_cap = Decimal(str(account.get("consistency_max_pct") or 30))

    # Daily risk check
    if daily_risk > 0:
        if daily_loss_after > daily_risk:
            broken.append(f"Daily risk exceeded ({daily_loss_after} > {daily_risk})")
        else:
            kept.append("Within daily risk cap")

    # Daily target check (informational)
    if daily_target > 0 and pnl_amount >= daily_target:
        kept.append("Daily profit target reached")

    # Consistency rule
    if consistency_on and trade_profit_total > 0 and largest_single_win > 0:
        share_pct = (largest_single_win / trade_profit_total) * Decimal("100")
        if share_pct > consistency_cap:
            broken.append(f"Consistency rule breached ({share_pct:.1f}% > {consistency_cap}%)")
        else:
            kept.append("Consistency rule satisfied")

    # Custom CRUD rules
    for r in rules:
        if not r.get("is_enforced", True):
            continue
        title = r.get("title", "Rule")
        kept.append(f"Evaluated: {title}")

    # Hard breach checks for real prop/competition accounts
    if is_strict_prop:
        if daily_dd_limit > 0 and daily_loss_after > daily_dd_limit:
            msg = f"Daily drawdown exceeded ({daily_loss_after} > {daily_dd_limit})"
            broken.append(msg)
            breach_reasons.append(msg)
            should_breach = True

        if max_dd_limit > 0 and max_dd_used_after > max_dd_limit:
            msg = f"Max drawdown exceeded ({max_dd_used_after} > {max_dd_limit})"
            broken.append(msg)
            breach_reasons.append(msg)
            should_breach = True

    return {
        "kept": kept,
        "broken": broken,
        "should_breach": should_breach,
        "breach_reasons": breach_reasons,
    }