-- Pulse Quant persistence schema
-- Apply in the Supabase SQL editor or via `supabase db push`.

create extension if not exists "pgcrypto";

create table if not exists market_snapshots (
    id uuid primary key default gen_random_uuid(),
    generated_at timestamptz not null default now(),
    data_status text not null,
    regime text not null,
    payload jsonb not null,
    created_at timestamptz not null default now()
);

create index if not exists market_snapshots_generated_at_idx
    on market_snapshots (generated_at desc);

create table if not exists option_chain_walls (
    id uuid primary key default gen_random_uuid(),
    underlying text not null,
    spot numeric not null,
    expiry date,
    pcr numeric,
    max_pain numeric,
    call_wall numeric,
    put_wall numeric,
    atm_iv numeric,
    iv_skew numeric,
    captured_at timestamptz not null default now()
);

create index if not exists option_chain_walls_underlying_idx
    on option_chain_walls (underlying, captured_at desc);

create table if not exists signals (
    id uuid primary key,
    category text not null,
    instrument text not null,
    direction text not null,
    strike numeric,
    entry numeric not null,
    stop_loss numeric not null,
    target_1 numeric not null,
    target_2 numeric not null,
    target_3 numeric not null,
    risk_reward numeric not null,
    confluence_score numeric not null,
    payload jsonb not null,
    generated_at timestamptz not null default now(),
    status text not null default 'active'
);

create index if not exists signals_generated_at_idx
    on signals (generated_at desc);
create index if not exists signals_category_idx
    on signals (category, generated_at desc);

create table if not exists signal_outcomes (
    id uuid primary key default gen_random_uuid(),
    signal_id uuid references signals (id) on delete cascade,
    outcome text not null,
    pnl numeric,
    notes text,
    recorded_at timestamptz not null default now()
);

create table if not exists stock_fundamentals (
    symbol text primary key,
    earnings_growth numeric,
    roe numeric,
    operating_margin numeric,
    debt_to_equity numeric,
    pe numeric,
    quality_score numeric,
    valuation_score numeric,
    composite numeric,
    notes text,
    updated_at timestamptz not null default now()
);

create table if not exists news_events (
    id text primary key,
    title text not null,
    category text not null,
    impact text not null,
    scheduled_at timestamptz not null,
    symbols text[] not null default '{}',
    summary text not null,
    gating boolean not null default false,
    created_at timestamptz not null default now()
);

create index if not exists news_events_scheduled_at_idx
    on news_events (scheduled_at desc);

alter table market_snapshots enable row level security;
alter table option_chain_walls enable row level security;
alter table signals enable row level security;
alter table signal_outcomes enable row level security;
alter table stock_fundamentals enable row level security;
alter table news_events enable row level security;
