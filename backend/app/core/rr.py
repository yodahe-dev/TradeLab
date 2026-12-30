from decimal import Decimal, ROUND_HALF_UP
from typing import Any


def _to_dec(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        d = Decimal(str(value))
        return d if d.is_finite() else None
    except Exception:
        return None


def compute_rr_fields(payload: dict[str, Any]) -> dict[str, Any]:
    """Compute and normalize planned_rr and realized_rr server-side."""
    entry = _to_dec(payload.get("entry_price"))
    sl = _to_dec(payload.get("stop_loss"))
    tp = _to_dec(payload.get("take_profit"))
    sl_money = abs(_to_dec(payload.get("sl_money_snapshot")) or Decimal("0"))
    tp_money = abs(_to_dec(payload.get("tp_money_snapshot")) or Decimal("0"))
    pnl = _to_dec(payload.get("pnl_amount")) or Decimal("0")
    journal_kind = str(payload.get("journal_kind") or "SIGNAL").upper()
    status = str(payload.get("status") or "WAITING").upper()

    planned_rr: Decimal | None = None
    if entry is not None and sl is not None and tp is not None and abs(entry - sl) > 0:
        risk_pts = abs(entry - sl)
        reward_pts = abs(tp - entry)
        planned_rr = (reward_pts / risk_pts).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    elif sl_money > 0 and tp_money > 0:
        planned_rr = (tp_money / sl_money).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)

    realized_rr: Decimal | None = _to_dec(payload.get("realized_rr"))
    if journal_kind == "REAL":
        if status == "WIN" and planned_rr is not None and planned_rr > 0:
            realized_rr = planned_rr
        elif status in ("LOSS", "SL") and sl_money > 0:
            realized_rr = Decimal("-1.0000")
        elif status == "BE":
            realized_rr = Decimal("0.0000")
        elif status == "MANUAL_CLOSE" and sl_money > 0:
            realized_rr = (pnl / sl_money).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)

    updated = dict(payload)
    if planned_rr is not None:
        updated["planned_rr"] = float(planned_rr)
    if realized_rr is not None:
        updated["realized_rr"] = float(realized_rr)
    return updated