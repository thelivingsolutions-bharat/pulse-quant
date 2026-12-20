-- Next-day / pre-market trading plans

create table if not exists trading_plans (
    id uuid primary key,
    plan_date date not null,
    session_label text not null,
    headline text,
    institutional_regime text,
    institutional_score numeric,
    payload jsonb not null,
    generated_at timestamptz not null default now()
);

create index if not exists trading_plans_plan_date_idx
    on trading_plans (plan_date desc, generated_at desc);

alter table trading_plans enable row level security;
