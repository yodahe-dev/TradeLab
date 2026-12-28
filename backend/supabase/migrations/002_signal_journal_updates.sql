create extension if not exists pgcrypto;
create extension if not exists pg_trgm;

-- 1. Add new columns to public.journal_entries without touching existing rows
alter table public.journal_entries
  add column if not exists journal_kind text not null default 'SIGNAL',
  add column if not exists is_signal boolean not null default true,
  add column if not exists executed_on_real_account boolean not null default false,
  add column if not exists skip_real_reason text,
  add column if not exists status text not null default 'WAITING',
  add column if not exists waiting_opened_at timestamptz not null default now(),
  add column if not exists swing_entry_date date,
  add column if not exists swing_target_date date,
  add column if not exists swing_notes text,
  add column if not exists has_before_image boolean not null default false,
  add column if not exists has_after_image boolean not null default false,
  add column if not exists is_finalized boolean not null default false,
  add column if not exists updated_at timestamptz not null default now();

-- Ensure trade_style defaults to 'scalp' for new rows (existing rows kept)
alter table public.journal_entries
  alter column trade_style set default 'scalp';

-- Generated waiting date (safe if not already present)
do $$
begin
  if not exists (
    select 1
    from information_schema.columns
    where table_schema = 'public'
      and table_name = 'journal_entries'
      and column_name = 'waiting_open_date'
  ) then
    alter table public.journal_entries
      add column waiting_open_date date
      generated always as ((waiting_opened_at at time zone 'UTC')::date) stored;
  end if;
end $$;

-- 2. Backfill existing rows so 100% signal equivalence holds without losing data
update public.journal_entries
set
  journal_kind = case
    when coalesce(is_real_trade, false) = true or upper(coalesce(journal_kind, '')) = 'REAL'
      then 'REAL'
    else 'SIGNAL'
  end,
  is_signal = true,
  is_real_trade = case
    when coalesce(is_real_trade, false) = true or upper(coalesce(journal_kind, '')) = 'REAL'
      then true
    else false
  end,
  executed_on_real_account = case
    when coalesce(is_real_trade, false) = true or upper(coalesce(journal_kind, '')) = 'REAL'
      then true
    else coalesce(executed_on_real_account, false)
  end,
  trade_style = case
    when trade_style in ('scalp', 'day', 'swing') then trade_style
    when lower(coalesce(trade_style, '')) in ('scalping', 'scalp') then 'scalp'
    when lower(coalesce(trade_style, '')) in ('intraday', 'day') then 'day'
    when lower(coalesce(trade_style, '')) = 'swing' then 'swing'
    else 'scalp'
  end,
  status = case
    when status in ('WAITING', 'WIN', 'LOSS', 'BE', 'SL', 'MANUAL_CLOSE') then status
    when upper(coalesce(result, '')) = 'WIN' then 'WIN'
    when upper(coalesce(result, '')) in ('LOSS', 'LOSE') then 'LOSS'
    when upper(coalesce(result, '')) in ('BE', 'BREAKEVEN') then 'BE'
    when upper(coalesce(result, '')) = 'SL' then 'SL'
    when upper(coalesce(result, '')) in ('MANUAL', 'MANUAL_CLOSE') then 'MANUAL_CLOSE'
    else 'WAITING'
  end,
  waiting_opened_at = coalesce(waiting_opened_at, opened_at, created_at, now());

-- 3. Add check constraints safely (NOT VALID first so existing odd rows don't block migration)
do $$
begin
  if not exists (
    select 1 from pg_constraint where conname = 'chk_journal_kind_values'
  ) then
    alter table public.journal_entries
      add constraint chk_journal_kind_values
      check (journal_kind in ('SIGNAL', 'REAL')) not valid;
  end if;

  if not exists (
    select 1 from pg_constraint where conname = 'chk_trade_style_values'
  ) then
    alter table public.journal_entries
      add constraint chk_trade_style_values
      check (trade_style in ('scalp', 'day', 'swing')) not valid;
  end if;

  if not exists (
    select 1 from pg_constraint where conname = 'chk_status_values'
  ) then
    alter table public.journal_entries
      add constraint chk_status_values
      check (status in ('WAITING', 'WIN', 'LOSS', 'BE', 'SL', 'MANUAL_CLOSE')) not valid;
  end if;

  if not exists (
    select 1 from pg_constraint where conname = 'chk_signal_equivalence'
  ) then
    alter table public.journal_entries
      add constraint chk_signal_equivalence
      check (
        (journal_kind = 'REAL' and is_signal = true and is_real_trade = true and account_id is not null)
        or
        (journal_kind = 'SIGNAL' and is_signal = true and is_real_trade = false)
      ) not valid;
  end if;

  if not exists (
    select 1 from pg_constraint where conname = 'chk_waiting_rules'
  ) then
    alter table public.journal_entries
      add constraint chk_waiting_rules
      check (
        (status = 'WAITING' and closed_at is null and waiting_opened_at is not null)
        or
        (status <> 'WAITING')
      ) not valid;
  end if;

  if not exists (
    select 1 from pg_constraint where conname = 'chk_swing_dates'
  ) then
    alter table public.journal_entries
      add constraint chk_swing_dates
      check (trade_style <> 'swing' or swing_entry_date is not null) not valid;
  end if;

  if not exists (
    select 1 from pg_constraint where conname = 'chk_finalized_requires_after_image'
  ) then
    alter table public.journal_entries
      add constraint chk_finalized_requires_after_image
      check (is_finalized = false or has_after_image = true) not valid;
  end if;
end $$;

create index if not exists idx_journal_user_kind_style_status
  on public.journal_entries (user_id, journal_kind, trade_style, status);

-- 4. Before / After attachments table
create table if not exists public.journal_attachments (
  id uuid primary key default gen_random_uuid(),
  journal_entry_id uuid not null references public.journal_entries(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete cascade,
  stage text not null check (stage in ('before', 'after')),
  storage_path text not null,
  public_url text,
  caption text,
  captured_at timestamptz not null default now(),
  created_at timestamptz not null default now()
);

create index if not exists idx_attachments_entry_stage
  on public.journal_attachments (journal_entry_id, stage);

-- 5. Keep has_before_image / has_after_image synced automatically
create or replace function public.sync_journal_image_flags()
returns trigger
language plpgsql
as $$
declare
  target_entry_id uuid;
  v_has_before boolean;
  v_has_after boolean;
begin
  target_entry_id := coalesce(new.journal_entry_id, old.journal_entry_id);

  select
    coalesce(bool_or(stage = 'before'), false),
    coalesce(bool_or(stage = 'after'), false)
  into v_has_before, v_has_after
  from public.journal_attachments
  where journal_entry_id = target_entry_id;

  update public.journal_entries
  set
    has_before_image = v_has_before,
    has_after_image = v_has_after,
    updated_at = now()
  where id = target_entry_id;

  return coalesce(new, old);
end;
$$;

drop trigger if exists trg_sync_journal_image_flags on public.journal_attachments;
create trigger trg_sync_journal_image_flags
after insert or update or delete on public.journal_attachments
for each row execute function public.sync_journal_image_flags();

-- 6. Analytics view
create or replace view public.v_signal_vs_real_analytics as
select
  user_id,
  trade_style,
  count(*) filter (where is_signal) as total_signals,
  count(*) filter (where journal_kind = 'REAL') as real_account_trades,
  count(*) filter (where journal_kind = 'SIGNAL' and not executed_on_real_account) as signal_only_skipped_trades,
  count(*) filter (where is_signal and status = 'WIN') as signal_wins,
  count(*) filter (where is_signal and status in ('LOSS', 'SL')) as signal_losses,
  count(*) filter (where is_signal and status = 'BE') as signal_be,
  count(*) filter (where is_signal and status = 'MANUAL_CLOSE') as signal_manual_closes,
  count(*) filter (where is_signal and status = 'WAITING') as signal_waiting,
  round(
    100.0 * count(*) filter (where is_signal and status = 'WIN')
    / nullif(count(*) filter (where is_signal and status in ('WIN', 'LOSS', 'SL', 'BE', 'MANUAL_CLOSE')), 0),
    2
  ) as signal_win_rate_pct,
  coalesce(sum(pnl_amount) filter (where journal_kind = 'REAL'), 0) as real_account_pnl,
  coalesce(avg(realized_rr) filter (where is_signal and realized_rr is not null), 0) as avg_signal_rr,
  count(*) filter (where is_signal and has_after_image) as entries_with_after_image,
  count(*) filter (where is_signal and has_before_image) as entries_with_before_image
from public.journal_entries
group by user_id, trade_style;