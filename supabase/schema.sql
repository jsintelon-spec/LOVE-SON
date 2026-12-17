create table if not exists public.analysis_history (
    id bigint generated always as identity primary key,
    user_id uuid not null references auth.users (id) on delete cascade,
    pair text not null,
    timeframe text not null,
    price double precision not null,
    rsi14 double precision,
    trend text not null,
    created_at timestamptz not null default now()
);

alter table public.analysis_history enable row level security;

drop policy if exists "Users can read their own analysis history"
    on public.analysis_history;
create policy "Users can read their own analysis history"
    on public.analysis_history for select
    to authenticated
    using ((select auth.uid()) = user_id);

drop policy if exists "Users can save their own analysis history"
    on public.analysis_history;
create policy "Users can save their own analysis history"
    on public.analysis_history for insert
    to authenticated
    with check ((select auth.uid()) = user_id);

grant select, insert on public.analysis_history to authenticated;
grant usage, select on sequence public.analysis_history_id_seq to authenticated;
