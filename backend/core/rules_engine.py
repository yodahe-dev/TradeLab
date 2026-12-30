from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


@dataclass
class RuleCheckResult:
    rule_id: str | None
    rule_type: str
    title: str
    rule_tier: str  # "HARD_BREACH" | "PERSONAL_GUARDRAIL"
    passed: bool
    triggered_breach: bool
    reason: str | None = None


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def evaluate_trade_rules(
    *,
    entry: dict[str, Any],
    rules: list[dict[str, Any]],
    upcoming_news_times: list[str] | None = None,
    daily_realized_pnl: float = 0.0,
    trades_today_count: int = 0,
) -> dict[str, Any]:
    """
    Evaluates both HARD_BREACH (prop firm / competition) and PERSONAL_GUARDRAIL rules.
    Personal rules never set account_breached=True; they only produce warnings/blocks
    and help protect hard rules (e.g., wider no-news buffer).
    """
    opened_at = _parse_iso(entry.get("opened_at")) or datetime.now(timezone.utc)
    news_times = [dt for t in (upcoming_news_times or []) if (dt := _parse_iso(t)) is not None]

    planned_rr = entry.get("planned_rr")
    sl_money = abs(float(entry.get("sl_money_snapshot") or 0.0))
    is_news_trade = bool(entry.get("is_news_trade"))

    checks: list[RuleCheckResult] = []
    hard_breaches: list[RuleCheckResult] = []
    personal_violations: list[RuleCheckResult] = []

    for rule in rules:
        if rule.get("is_enforced") is False:
            continue

        tier = str(rule.get("rule_tier") or "PERSONAL_GUARDRAIL").upper()
        if tier not in ("HARD_BREACH", "PERSONAL_GUARDRAIL"):
            tier = "PERSONAL_GUARDRAIL"

        rule_type = str(rule.get("rule_type") or "custom").lower()
        title = str(rule.get("title") or rule_type)
        threshold = rule.get("threshold_value")
        cfg = rule.get("config_json") or {}
        buffer_mins = int(rule.get("news_buffer_minutes") or cfg.get("news_buffer_minutes") or 0)

        passed = True
        reason: str | None = None

        if rule_type in ("no_news", "news_restriction"):
            in_news_window = False
            if buffer_mins > 0 and news_times:
                for news_dt in news_times:
                    delta_mins = abs((opened_at - news_dt).total_seconds()) / 60.0
                    if delta_mins <= buffer_mins:
                        in_news_window = True
                        break
            if is_news_trade or in_news_window:
                passed = False
                reason = f"Trade inside no-news window ({buffer_mins}m buffer)"

        elif rule_type == "daily_loss_limit" and threshold is not None:
            projected_loss = abs(min(0.0, daily_realized_pnl)) + sl_money
            if projected_loss > float(threshold):
                passed = False
                reason = f"Projected daily loss {projected_loss:.2f} exceeds limit {float(threshold):.2f}"

        elif rule_type == "max_trades_per_day" and threshold is not None:
            if (trades_today_count + 1) > int(threshold):
                passed = False
                reason = f"Trade count {trades_today_count + 1} exceeds daily cap {int(threshold)}"

        elif rule_type == "min_rr" and threshold is not None and planned_rr is not None:
            if float(planned_rr) < float(threshold):
                passed = False
                reason = f"Planned R:R {float(planned_rr):.2f} below minimum {float(threshold):.2f}"

        triggered_breach = (not passed) and (tier == "HARD_BREACH")
        result = RuleCheckResult(
            rule_id=rule.get("id"),
            rule_type=rule_type,
            title=title,
            rule_tier=tier,
            passed=passed,
            triggered_breach=triggered_breach,
            reason=reason,
        )
        checks.append(result)

        if not passed:
            if tier == "HARD_BREACH":
                hard_breaches.append(result)
            else:
                personal_violations.append(result)

    return {
        "passed": len(hard_breaches) == 0 and len(personal_violations) == 0,
        "account_breached": len(hard_breaches) > 0,
        "hard_breaches": [r.__dict__ for r in hard_breaches],
        "personal_violations": [r.__dict__ for r in personal_violations],
        "checks": [r.__dict__ for r in checks],
    }