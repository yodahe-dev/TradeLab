from datetime import datetime
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel, Field


class PairCreate(BaseModel):
    symbol: str = Field(..., min_length=2, max_length=32)
    asset_class: Literal["forex", "metals", "indices", "crypto", "competition"] = "forex"
    pip_size: Decimal = Decimal("0.01")
    contract_size: Decimal = Decimal("100000")
    is_active: bool = True


class PairUpdate(BaseModel):
    symbol: str | None = None
    asset_class: Literal["forex", "metals", "indices", "crypto", "competition"] | None = None
    pip_size: Decimal | None = None
    contract_size: Decimal | None = None
    is_active: bool | None = None


class AccountCreate(BaseModel):
    name: str
    category: Literal["real_cash", "prop_firm", "competition"] = "prop_firm"
    prop_firm_name: str | None = None
    evaluation_stage: Literal["phase_1", "phase_2", "phase_3", "funded", "instant", "standard"] = "phase_1"
    currency_unit: Literal["USD", "CENT"] = "USD"
    balance: Decimal = Decimal("0")
    max_drawdown_amount: Decimal = Decimal("0")
    daily_drawdown_amount: Decimal = Decimal("0")
    consistency_enabled: bool = False
    consistency_max_pct: Decimal = Decimal("30")
    risk_per_day_amount: Decimal = Decimal("0")
    target_per_day_amount: Decimal = Decimal("0")
    default_lot_size: Decimal = Decimal("0.01")
    sl_money_amount: Decimal = Decimal("0")
    tp_money_amount: Decimal = Decimal("0")
    linked_parent_account_id: str | None = None


class AccountLinkCreate(BaseModel):
    linked_account_id: str
    link_label: str = "group"


class RuleUpsert(BaseModel):
    source: Literal["firm", "user"] = "user"
    rule_type: Literal["max_dd", "daily_dd", "daily_risk", "daily_target", "consistency", "news", "custom"] = "custom"
    title: str
    threshold_value: Decimal | None = None
    is_enforced: bool = True


class TradeCreateV3(BaseModel):
    pair_id: str | None = None
    symbol: str | None = None
    account_id: str | None = None
    trade_style: Literal["scalp", "day", "swing"] = "day"
    side: Literal["BUY", "SELL"] = "BUY"
    result: Literal["TP", "SL", "BE", "MANUAL", "OPEN"] = "OPEN"
    is_real_trade: bool = True
    is_news_trade: bool = False
    create_shadow_pair: bool = True
    lot_size: Decimal | None = None
    entry_price: Decimal | None = None
    stop_loss: Decimal | None = None
    take_profit: Decimal | None = None
    pnl_amount: Decimal | None = None  # Required/used for MANUAL or BE custom close
    opened_at: datetime | None = None
    closed_at: datetime | None = None
    emotion_id: str | None = None
    notes: str | None = None