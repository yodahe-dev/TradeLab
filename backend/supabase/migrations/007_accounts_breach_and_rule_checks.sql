-- 007_accounts_breach_and_rule_checks.sql
alter table public.trading_accounts
  add column if not exists is_breached boolean not null default false,
  add column if not exists breach_reason text,
  add column if not exists breached_at timestamptz;

create table if not exists public.journal_rule_checks (
  id uuid primary key default gen_random_uuid(),
  journal_entry_id uuid not null references public.journal_entries(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete cascade,
  account_id uuid references public.trading_accounts(id) on delete set null,
  rule_id uuid references public.trading_rules(id) on delete set null,
  rule_type text not null,
  rule_tier text not null default 'PERSONAL_GUARDRAIL',
  severity text not null default 'SOFT',
  passed boolean not null default true,
  triggered_breach boolean not null default false,
  override_reason text,
  reason text,
  evaluated_at timestamptz not null default now()
);

alter table public.journal_rule_checks
  add column if not exists account_id uuid references public.trading_accounts(id) on delete set null,
  add column if not exists rule_tier text not null default 'PERSONAL_GUARDRAIL',
  add column if not exists severity text not null default 'SOFT',
  add column if not exists override_reason text,
  add column if not exists reason text,
  add column if not exists evaluated_at timestamptz not null default now();

create index if not exists idx_journal_rule_checks_entry_severity
  on public.journal_rule_checks (journal_entry_id, severity);

alter table public.account_rule_state
  add column if not exists last_daily_reset date not null default current_date,
  add column if not exists last_weekly_reset date not null default current_date,
  add column if not exists last_monthly_reset date not null default current_date;

create or replace function public.reset_account_rule_periods(p_account_id uuid)
returns void
language plpgsql
as $$
declare
  v_today date := current_date;
  v_week_start date := date_trunc('week', now())::date;
  v_month_start date := date_trunc('month', now())::date;
begin
  update public.account_rule_state
  set
    daily_pnl = case when last_daily_reset < v_today then 0 else daily_pnl end,
    trades_today = case when last_daily_reset < v_today then 0 else trades_today end,
    pair_trades_today = case when last_daily_reset < v_today then '{}'::jsonb else pair_trades_today end,
    last_daily_reset = case when last_daily_reset < v_today then v_today else last_daily_reset end,
    weekly_pnl = case when last_weekly_reset < v_week_start then 0 else weekly_pnl end,
    last_weekly_reset = case when last_weekly_reset < v_week_start then v_week_start else last_weekly_reset end,
    monthly_pnl = case when last_monthly_reset < v_month_start then 0 else monthly_pnl end,
    last_monthly_reset = case when last_monthly_reset < v_month_start then v_month_start else last_monthly_reset end,
    updated_at = now()
  where account_id = p_account_id;
end;
$$;