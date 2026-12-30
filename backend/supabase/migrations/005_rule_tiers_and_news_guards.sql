-- 005_rule_tiers_and_news_guards.sql
-- Supports two rule tiers on accounts & competitions:
--   1. HARD_BREACH: prop firm / competition rules that can breach/fail an account
--   2. PERSONAL_GUARDRAIL: trader's own rules (buffer/protection; never marks account breached by itself)

alter table public.account_rules
  add column if not exists competition_id uuid references public.competitions(id) on delete cascade,
  add column if not exists rule_tier text not null default 'PERSONAL_GUARDRAIL',
  add column if not exists enforcement_mode text not null default 'warn',
  add column if not exists config_json jsonb not null default '{}'::jsonb,
  add column if not exists news_buffer_minutes integer not null default 0;

do $$
begin
  if not exists (
    select 1 from pg_constraint where conname = 'chk_account_rules_tier'
  ) then
    alter table public.account_rules
      add constraint chk_account_rules_tier
      check (rule_tier in ('HARD_BREACH', 'PERSONAL_GUARDRAIL')) not valid;
  end if;

  if not exists (
    select 1 from pg_constraint where conname = 'chk_account_rules_enforcement'
  ) then
    alter table public.account_rules
      add constraint chk_account_rules_enforcement
      check (enforcement_mode in ('allow', 'warn', 'block_submit', 'breach_account')) not valid;
  end if;
end $$;

-- Optional: attach competition-level no-news & risk config directly
alter table public.competitions
  add column if not exists block_news_trades boolean not null default true,
  add column if not exists news_window_minutes integer not null default 5;

-- Record rule evaluations per journal entry without mutating account breach state for personal rules
create table if not exists public.journal_rule_checks (
  id uuid primary key default gen_random_uuid(),
  journal_entry_id uuid not null references public.journal_entries(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete cascade,
  rule_id uuid references public.account_rules(id) on delete set null,
  rule_tier text not null check (rule_tier in ('HARD_BREACH', 'PERSONAL_GUARDRAIL')),
  rule_type text not null,
  passed boolean not null,
  triggered_breach boolean not null default false,
  reason text,
  evaluated_at timestamptz not null default now()
);

create index if not exists idx_journal_rule_checks_entry
  on public.journal_rule_checks (journal_entry_id, rule_tier);