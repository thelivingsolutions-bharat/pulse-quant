-- In-app notification feed

create table if not exists notifications (
    id uuid primary key,
    category text not null,
    title text not null,
    body text not null,
    severity text not null default 'info',
    dedupe_key text not null,
    read boolean not null default false,
    payload jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now()
);

create index if not exists notifications_created_at_idx
    on notifications (created_at desc);
create index if not exists notifications_unread_idx
    on notifications (read, created_at desc);

alter table notifications enable row level security;
