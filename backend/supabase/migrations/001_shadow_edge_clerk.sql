create extension if not exists pgcrypto;
create extension if not exists pg_trgm;

-- Users (synced from Clerk JWT / webhook / JIT)
create table if not exists public.users (
  id uuid primary key default gen_random_uuid(),
  clerk_user_id text not null unique,
  email text,
  full_name text,
  avatar_url text,
  last_seen_at timestamptz not null default now(),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists idx_users_clerk_user_id on public.users (clerk_user_id);

-- Pairs catalog (searchable per user)
create table if not exists public.pairs (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.users(id) on delete cascade,
  symbol text not null,
  asset_class text not null default 'forex',
  pip_size numeric(18, 8) not null default 0.01,
  contract_size numeric(18, 4) not null default 100000,
  is_active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, symbol)
);

create index if not exists idx_pairs_symbol_trgm on public.pairs using gin (symbol gin_trgm_ops);

-- Trading accounts (real USD/CENT, prop_firm, competition)
create table if not exists public.trading_accounts (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.users(id) on delete cascade,
  linked_parent_account_id uuid references public.trading_accounts(id) on delete set null,
  name text not null,
  category text not null default 'prop_firm',
  prop_firm_name text,
  evaluation_stage text not null default 'phase_1',
  currency_unit text not null default 'USD',
  balance numeric(18, 2) not null default 0,
  initial_balance numeric(18, 2) not null default 0,
  peak_balance numeric(18, 2) not null default 0,
  daily_loss_used numeric(18, 2) not null default 0,
  max_drawdown_amount numeric(18, 2) not null default 0,
  daily_drawdown_amount numeric(18, 2) not null default 0,
  consistency_enabled boolean not null default false,
  consistency_max_pct numeric(6, 2) not null default 30.0,
  risk_per_day_amount numeric(18, 2) not null default 0,
  target_per_day_amount numeric(18, 2) not null default 0,
  default_lot_size numeric(12, 4) not null default 0.01,
  sl_money_amount numeric(18, 2) not null default 0,
  tp_money_amount numeric(18, 2) not null default 0,
  wins_count integer not null default 0,
  losses_count integer not null default 0,
  breakeven_count integer not null default 0,
  is_breached boolean not null default false,
  breach_reason text,
  breached_at timestamptz,
  is_active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists idx_accounts_user_category
  on public.trading_accounts (user_id, category, is_breached);

-- Many-to-many account links
create table if not exists public.account_links (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.users(id) on delete cascade,
  primary_account_id uuid not null references public.trading_accounts(id) on delete cascade,
  linked_account_id uuid not null references public.trading_accounts(id) on delete cascade,
  link_label text not null default 'group',
  created_at timestamptz not null default now(),
  unique (primary_account_id, linked_account_id)
);

-- Rules CRUD (firm + user)
create table if not exists public.account_rules (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.users(id) on delete cascade,
  account_id uuid not null references public.trading_accounts(id) on delete cascade,
  source text not null default 'user',
  rule_type text not null default 'custom',
  title text not null,
  threshold_value numeric(18, 4),
  is_enforced boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- Emotions CRUD
create table if not exists public.account_emotions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.users(id) on delete cascade,
  account_id uuid not null references public.trading_accounts(id) on delete cascade,
  label text not null,
  polarity text not null default 'neutral',
  created_at timestamptz not null default now(),
  unique (account_id, label)
);

-- Journal entries (REAL + SHADOW_EDGE paired via setup_group_id)
create table if not exists public.journal_entries (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.users(id) on delete cascade,
  account_id uuid references public.trading_accounts(id) on delete set null,
  pair_id uuid not null references public.pairs(id) on delete restrict,
  setup_group_id uuid not null default gen_random_uuid(),
  journal_kind text not null default 'REAL',
  is_real_trade boolean not null default true,
  is_news_trade boolean not null default false,
  trade_style text not null default 'day',
  side text not null default 'BUY',
  result text not null default 'OPEN',
  lot_size numeric(12, 4),
  entry_price numeric(18, 6),
  stop_loss numeric(18, 6),
  take_profit numeric(18, 6),
  planned_rr numeric(10, 4),
  realized_rr numeric(10, 4),
  pnl_amount numeric(18, 2) not null default 0,
  tp_money_snapshot numeric(18, 2) not null default 0,
  sl_money_snapshot numeric(18, 2) not null default 0,
  opened_at timestamptz not null default now(),
  closed_at timestamptz,
  opened_day text,
  opened_time text,
  opened_session text,
  opened_sessions jsonb not null default '[]'::jsonb,
  closed_day text,
  closed_time text,
  closed_session text,
  closed_sessions jsonb not null default '[]'::jsonb,
  minute_bucket text,
  emotion_id uuid references public.account_emotions(id) on delete set null,
  rules_kept jsonb not null default '[]'::jsonb,
  rules_broken jsonb not null default '[]'::jsonb,
  notes text,
  created_at timestamptz not null default now()
);

create index if not exists idx_journal_user_pair_opened
  on public.journal_entries (user_id, pair_id, opened_at desc);

-- Optional short-lived handoff codes (if exchanging web -> API)
create table if not exists public.extension_handoff_codes (
  code text primary key,
  clerk_user_id text not null,
  expires_at timestamptz not null,
  consumed_at timestamptz,
  created_at timestamptz not null default now()
);