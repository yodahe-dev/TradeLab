create extension if not exists pgcrypto;

-- 1. Competitions
create table if not exists public.competitions (
  id uuid primary key default gen_random_uuid(),
  owner_user_id uuid not null references public.users(id) on delete cascade,
  name text not null,
  host_name text,
  starts_at timestamptz,
  ends_at timestamptz,
  starting_balance numeric(18, 2) not null default 0,
  rules_json jsonb not null default '{}'::jsonb,
  status text not null default 'active'
    check (status in ('draft', 'active', 'completed', 'archived')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- 2. Copy-trade providers (who the copy trade came from)
create table if not exists public.copy_trade_streams (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.users(id) on delete cascade,
  provider_name text not null,
  provider_handle text,
  lot_multiplier numeric(10, 4) not null default 1.0,
  is_active boolean not null default true,
  notes text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists idx_copy_streams_user
  on public.copy_trade_streams (user_id, is_active);

-- 3. Extend journal_entries (non-destructive)
alter table public.journal_entries
  add column if not exists competition_id uuid references public.competitions(id) on delete set null,
  add column if not exists copy_stream_id uuid references public.copy_trade_streams(id) on delete set null,
  add column if not exists execution_source text not null default 'own',
  add column if not exists copy_copied_to_account boolean not null default false,
  add column if not exists copy_reference_pnl numeric(18, 2),
  add column if not exists manual_pnl_provided boolean not null default false;

-- Safe constraints (NOT VALID so legacy rows never block migration)
do $$
begin
  if not exists (
    select 1 from pg_constraint where conname = 'chk_journal_execution_source'
  ) then
    alter table public.journal_entries
      add constraint chk_journal_execution_source
      check (execution_source in ('own', 'copy_trade', 'signal_only', 'competition')) not valid;
  end if;

  if not exists (
    select 1 from pg_constraint where conname = 'chk_real_requires_sl_tp_money'
  ) then
    alter table public.journal_entries
      add constraint chk_real_requires_sl_tp_money
      check (
        journal_kind <> 'REAL'
        or (
          account_id is not null
          and sl_money_snapshot is not null
          and tp_money_snapshot is not null
        )
      ) not valid;
  end if;

  if not exists (
    select 1 from pg_constraint where conname = 'chk_real_manual_or_be_requires_pnl'
  ) then
    alter table public.journal_entries
      add constraint chk_real_manual_or_be_requires_pnl
      check (
        not (journal_kind = 'REAL' and status in ('MANUAL_CLOSE', 'BE'))
        or (manual_pnl_provided = true and pnl_amount is not null)
      ) not valid;
  end if;
end $$;

create index if not exists idx_journal_user_copy_comp
  on public.journal_entries (user_id, copy_stream_id, competition_id);

-- 4. Auto-calculate PnL for REAL TP/SL closes
create or replace function public.apply_real_trade_pnl()
returns trigger
language plpgsql
as $$
begin
  if new.journal_kind = 'REAL' then
    if new.status = 'WIN' then
      new.pnl_amount := abs(coalesce(new.tp_money_snapshot, 0));
    elsif new.status in ('LOSS', 'SL') then
      new.pnl_amount := -abs(coalesce(new.sl_money_snapshot, 0));
    end if;
    -- For 'MANUAL_CLOSE' or 'BE', app must pass exact pnl_amount and manual_pnl_provided = true
  else
    -- Non-real signals/tracked copy trades do not affect real account PnL
    new.pnl_amount := 0;
  end if;
  return new;
end;
$$;

drop trigger if exists trg_apply_real_trade_pnl on public.journal_entries;
create trigger trg_apply_real_trade_pnl
before insert or update of journal_kind, status, sl_money_snapshot, tp_money_snapshot, pnl_amount
on public.journal_entries
for each row execute function public.apply_real_trade_pnl();

-- 5. Unified Analyzer View (Real, Signals, Copy Providers, Competitions)
create or replace view public.v_trade_analyzer as
select
  j.user_id,
  j.journal_kind,
  j.execution_source,
  j.trade_style,
  j.copy_stream_id,
  c.provider_name as copy_provider_name,
  j.competition_id,
  comp.name as competition_name,
  count(*) filter (where j.is_signal) as total_signals,
  count(*) filter (where j.journal_kind = 'REAL') as real_trades,
  count(*) filter (where j.copy_stream_id is not null and j.copy_copied_to_account) as copied_on_real_count,
  count(*) filter (where j.copy_stream_id is not null and not j.copy_copied_to_account) as copy_tracked_only_count,
  count(*) filter (where j.status = 'WIN') as wins,
  count(*) filter (where j.status in ('LOSS', 'SL')) as losses,
  count(*) filter (where j.status = 'BE') as breakevens,
  count(*) filter (where j.status = 'MANUAL_CLOSE') as manual_closes,
  count(*) filter (where j.status = 'WAITING') as waiting_count,
  round(
    100.0 * count(*) filter (where j.status = 'WIN')
    / nullif(count(*) filter (where j.status in ('WIN', 'LOSS', 'SL', 'BE', 'MANUAL_CLOSE')), 0),
    2
  ) as win_rate_pct,
  coalesce(sum(j.pnl_amount) filter (where j.journal_kind = 'REAL'), 0) as real_pnl,
  coalesce(sum(j.copy_reference_pnl) filter (where j.copy_stream_id is not null), 0) as copy_provider_pnl,
  coalesce(
    sum(j.copy_reference_pnl) filter (where j.copy_stream_id is not null and not j.copy_copied_to_account),
    0
  ) as copy_skipped_pnl
from public.journal_entries j
left join public.copy_trade_streams c on c.id = j.copy_stream_id
left join public.competitions comp on comp.id = j.competition_id
group by
  j.user_id,
  j.journal_kind,
  j.execution_source,
  j.trade_style,
  j.copy_stream_id,
  c.provider_name,
  j.competition_id,
  comp.name;