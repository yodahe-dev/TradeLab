-- 004_journal_rr_and_sync.sql
alter table public.journal_entries
  add column if not exists planned_rr numeric(10, 4),
  add column if not exists realized_rr numeric(10, 4),
  add column if not exists status text not null default 'WAITING',
  add column if not exists updated_at timestamptz not null default now();

create or replace function public.compute_journal_rr()
returns trigger
language plpgsql
as $$
declare
  v_risk_price numeric;
  v_reward_price numeric;
  v_sl_money numeric;
  v_tp_money numeric;
begin
  -- Planned R:R from price levels first, fallback to money snapshots
  if new.entry_price is not null
     and new.stop_loss is not null
     and new.take_profit is not null
     and abs(new.entry_price - new.stop_loss) > 0 then
    v_risk_price := abs(new.entry_price - new.stop_loss);
    v_reward_price := abs(new.take_profit - new.entry_price);
    new.planned_rr := round((v_reward_price / v_risk_price)::numeric, 4);
  else
    v_sl_money := abs(coalesce(new.sl_money_snapshot, 0));
    v_tp_money := abs(coalesce(new.tp_money_snapshot, 0));
    if v_sl_money > 0 and v_tp_money > 0 then
      new.planned_rr := round((v_tp_money / v_sl_money)::numeric, 4);
    end if;
  end if;

  -- Realized R:R for REAL trades
  if coalesce(new.journal_kind, 'SIGNAL') = 'REAL' then
    v_sl_money := abs(coalesce(new.sl_money_snapshot, 0));
    if new.status = 'WIN' and coalesce(new.planned_rr, 0) > 0 then
      new.realized_rr := new.planned_rr;
    elsif new.status in ('LOSS', 'SL') and v_sl_money > 0 then
      new.realized_rr := -1;
    elsif new.status = 'BE' then
      new.realized_rr := 0;
    elsif new.status = 'MANUAL_CLOSE' and v_sl_money > 0 then
      new.realized_rr := round((coalesce(new.pnl_amount, 0) / v_sl_money)::numeric, 4);
    end if;
  end if;

  new.updated_at := now();
  return new;
end;
$$;

drop trigger if exists trg_compute_journal_rr on public.journal_entries;
create trigger trg_compute_journal_rr
before insert or update of
  entry_price, stop_loss, take_profit,
  sl_money_snapshot, tp_money_snapshot,
  pnl_amount, status, journal_kind
on public.journal_entries
for each row execute function public.compute_journal_rr();

update public.journal_entries
set updated_at = coalesce(updated_at, now())
where planned_rr is null or realized_rr is null;