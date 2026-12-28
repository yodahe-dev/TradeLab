from datetime import date, datetime
from typing import Literal
from pydantic import BaseModel, Field, model_validator

JournalKind = Literal["SIGNAL", "REAL"]
ExecutionSource = Literal["own", "copy_trade", "signal_only", "competition"]
TradeStyle = Literal["scalp", "day", "swing"]
TradeStatus = Literal["WAITING", "WIN", "LOSS", "BE", "SL", "MANUAL_CLOSE"]
TradeSide = Literal["BUY", "SELL"]
AttachmentStage = Literal["before", "after"]


class PairCreate(BaseModel):
    symbol: str
    asset_class: str = "forex"
    pip_size: float = 0.01
    contract_size: float = 100000
    is_active: bool = True


class PairUpdate(BaseModel):
    symbol: str | None = None
    asset_class: str | None = None
    pip_size: float | None = None
    contract_size: float | None = None
    is_active: bool | None = None


class AccountCreate(BaseModel):
    name: str
    category: str = "prop_firm"
    prop_firm_name: str | None = None
    evaluation_stage: str = "phase_1"
    currency_unit: str = "USD"
    balance: float = 0
    initial_balance: float = 0
    default_lot_size: float = 0.01


class AccountUpdate(BaseModel):
    name: str | None = None
    category: str | None = None
    prop_firm_name: str | None = None
    evaluation_stage: str | None = None
    balance: float | None = None
    is_breached: bool | None = None
    breach_reason: str | None = None
    is_active: bool | None = None


class CompetitionCreate(BaseModel):
    name: str
    host_name: str | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    starting_balance: float = 0
    rules_json: dict = Field(default_factory=dict)
    status: Literal["draft", "active", "completed", "archived"] = "active"


class CompetitionUpdate(BaseModel):
    name: str | None = None
    host_name: str | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    starting_balance: float | None = None
    rules_json: dict | None = None
    status: Literal["draft", "active", "completed", "archived"] | None = None


class CopyStreamCreate(BaseModel):
    provider_name: str
    provider_handle: str | None = None
    lot_multiplier: float = 1.0
    is_active: bool = True
    notes: str | None = None


class CopyStreamUpdate(BaseModel):
    provider_name: str | None = None
    provider_handle: str | None = None
    lot_multiplier: float | None = None
    is_active: bool | None = None
    notes: str | None = None


class JournalCreate(BaseModel):
    pair_id: str
    account_id: str | None = None
    competition_id: str | None = None
    copy_stream_id: str | None = None
    setup_group_id: str | None = None

    journal_kind: JournalKind = "SIGNAL"
    execution_source: ExecutionSource = "signal_only"
    copy_copied_to_account: bool = False
    copy_reference_pnl: float | None = None

    trade_style: TradeStyle = "scalp"
    side: TradeSide = "BUY"
    status: TradeStatus = "WAITING"
    waiting_opened_at: datetime | None = None

    swing_entry_date: date | None = None
    swing_target_date: date | None = None
    swing_notes: str | None = None
    is_news_trade: bool = False

    lot_size: float | None = None
    entry_price: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    planned_rr: float | None = None
    realized_rr: float | None = None

    sl_money_snapshot: float | None = None
    tp_money_snapshot: float | None = None
    pnl_amount: float = 0
    manual_pnl_provided: bool = False

    notes: str | None = None
    is_finalized: bool = False
    has_before_image: bool = False
    has_after_image: bool = False

    @model_validator(mode="after")
    def validate_rules(self) -> "JournalCreate":
        if self.status == "WAITING" and not self.waiting_opened_at:
            self.waiting_opened_at = datetime.utcnow()

        if self.trade_style == "swing" and not self.swing_entry_date:
            raise ValueError("swing trades require swing_entry_date")

        if self.journal_kind == "REAL":
            if not self.account_id:
                raise ValueError("REAL trades require account_id")
            if self.sl_money_snapshot is None or self.tp_money_snapshot is None:
                raise ValueError("REAL trades require sl_money_snapshot and tp_money_snapshot")
            if self.status in ("MANUAL_CLOSE", "BE") and not self.manual_pnl_provided:
                raise ValueError("REAL MANUAL_CLOSE or BE trades require manual_pnl_provided=true and pnl_amount")
        return self


class JournalUpdate(BaseModel):
    account_id: str | None = None
    competition_id: str | None = None
    copy_stream_id: str | None = None
    journal_kind: JournalKind | None = None
    execution_source: ExecutionSource | None = None
    copy_copied_to_account: bool | None = None
    copy_reference_pnl: float | None = None

    trade_style: TradeStyle | None = None
    side: TradeSide | None = None
    status: TradeStatus | None = None

    swing_entry_date: date | None = None
    swing_target_date: date | None = None
    swing_notes: str | None = None

    lot_size: float | None = None
    realized_rr: float | None = None
    sl_money_snapshot: float | None = None
    tp_money_snapshot: float | None = None
    pnl_amount: float | None = None
    manual_pnl_provided: bool | None = None
    closed_at: datetime | None = None
    notes: str | None = None
    is_finalized: bool | None = None


class AttachmentCreate(BaseModel):
    journal_entry_id: str
    stage: AttachmentStage
    storage_path: str
    public_url: str | None = None
    caption: str | None = None


class CalcInput(BaseModel):
    entry: float | None = None
    sl: float | None = None
    tp: float | None = None
    pip_scale: float = 10000
    rr: float | None = None
    risk_amount: float | None = None
    target_amount: float | None = None
