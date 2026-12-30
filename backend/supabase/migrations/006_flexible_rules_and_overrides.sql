-- 006_flexible_rules_and_overrides.sql
-- Flexible rule sets, account checkbox inheritance, overrides, period targets/losses,
-- pair/cooldown rules, and 3-tier severity: SOFT | MID | HARD.

create table if not exists public.rule_sets (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.users(id) on delete cascade,
  name text not null,
  scope text not null default 'custom'
    check (scope in ('general', 'prop_firm', 'competition', 'custom')),
  description text,
  is_active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.trading_rules (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.users(id) on delete cascade,
  rule_set_id uuid references public.rule_sets(id) on delete set null,
  competition_id uuid references public.competitions(id) on delete cascade,
  pair_id uuid references public.pairs(id) on delete set null,
  title text not null,
  rule_type text not null check (rule_type in (
    'daily_loss', 'weekly_loss', 'monthly_loss', 'total_loss',
    'daily_target', 'weekly_target', 'monthly_target',
    'max_trades_day', 'max_pair_trades_day',
    'cooldown_after_loss_mins', 'pair_cooldown_after_loss_mins',
    'consecutive_losses_lock', 'min_rr', 'no_news', 'custom'
  )),
  severity text not null default 'SOFT'
    check (severity in ('SOFT', 'MID', 'HARD')),
  unit text not null default 'pct'
    check (unit in ('pct', 'usd', 'rr', 'count', 'minutes', 'bool')),
  threshold_value numeric(18, 4),
  period_reset text not null default 'none'
    check (period_reset in ('none', 'daily', 'weekly', 'monthly')),
  news_buffer_minutes integer not null default 0,
  allow_override_on_mid boolean not null default true,
  config_json jsonb not null default '{}'::jsonb,
  is_enabled boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- Checkbox inheritance per account (e.g. include general/prop rule sets)
create table if not exists public.account_rule_set_links (
  id uuid primary key default gen_random_uuid(),
  account_id uuid not null references public.trading_accounts(id) on delete cascade,
  rule_set_id uuid not null references public.rule_sets(id) on delete cascade,
  enabled boolean not null default true,
  created_at timestamptz not null default now(),
  unique (account_id, rule_set_id)
);

-- Per-account checkbox enable/disable + value/severity overrides
create table if not exists public.account_rule_overrides (
  id uuid primary key default gen_random_uuid(),
  account_id uuid not null references public.trading_accounts(id) on delete cascade,
  rule_id uuid not null references public.trading_rules(id) on delete cascade,
  enabled boolean not null default true,
  override_severity text check (override_severity in ('SOFT', 'MID', 'HARD')),
  override_threshold numeric(18, 4),
  override_news_buffer_minutes integer,
  override_config_json jsonb,
  updated_at timestamptz not null default now(),
  unique (account_id, rule_id)
);

-- Runtime state for cooldowns & streaks (fast lookup before trade entry)
create table if not exists public.account_rule_state (
  account_id uuid primary key references public.trading_accounts(id) on delete cascade,
  last_loss_at timestamptz,
  last_pair_loss_at jsonb not null default '{}'::jsonb,
  consecutive_losses integer not null default 0,
  trades_today integer not null default 0,
  pair_trades_today jsonb not null default '{}'::jsonb,
  daily_pnl numeric(18, 2) not null default 0,
  weekly_pnl numeric(18, 2) not null default 0,
  monthly_pnl numeric(18, 2) not null default 0,
  updated_at timestamptz not null default now()
);

create index if not exists idx_trading_rules_user_type
  on public.trading_rules (user_id, rule_type, is_enabled);
create index if not exists idx_rule_overrides_account
  on public.account_rule_overrides (account_id, enabled);