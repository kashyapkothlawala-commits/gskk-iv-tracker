-- GSKK VolEdge: one setup for the rights of all private pages and for Ask AI (same as part 11 of supabase/setup.sql).
-- Supabase → SQL Editor → paste → Run. Safe to run again: ticks already given and the Ask AI settings stay.
alter table public.members
  add column if not exists can_calls   boolean not null default false,
  add column if not exists can_cycle   boolean not null default false,
  add column if not exists can_gann    boolean not null default false,
  add column if not exists can_trap    boolean not null default false,
  add column if not exists can_plan    boolean not null default false,
  add column if not exists can_history boolean not null default false,
  add column if not exists can_longshort boolean not null default false,
  add column if not exists can_decay   boolean not null default false,
  add column if not exists can_updates boolean not null default false,
  add column if not exists can_planner boolean not null default false,
  add column if not exists can_iv_dl   boolean not null default false,   -- only the IV dashboard's own Excel (CSV) button
  add column if not exists can_download boolean not null default false;   -- Excel files need this tick too (part 5)

-- who may download Excel / CSV (same as part 5)
create or replace function public.can_download() returns boolean
language sql stable security definer set search_path = public as $$
  select exists (
    select 1 from members
    where lower(email) = my_email()
      and (plan = 'admin' or (plan in ('free','paid') and can_download
           and (expires_on is null or expires_on >= (now() at time zone 'Asia/Kolkata')::date)))
  )
$$;
grant execute on function public.can_download() to authenticated;

-- the private bucket (members have no way into it except the rule at the end)
insert into storage.buckets (id, name, public) values ('owner', 'owner', false)
  on conflict (id) do update set public = false;
drop policy if exists "owner: admin reads" on storage.objects;
create policy "owner: admin reads" on storage.objects
  for select to authenticated using (bucket_id = 'owner' and public.is_admin());

-- the pages the logged-in user may open. An expired or blocked member gets none.
create or replace function public.my_pages() returns text[]
language sql stable security definer set search_path = public as $$
  select coalesce((
    select case
      when plan = 'admin' then array['calls','cycle','gann','trap','plan','history','history_xl','longshort','decay','updates','planner']
      when plan in ('free','paid') and (expires_on is null or expires_on >= (now() at time zone 'Asia/Kolkata')::date)
        then array_remove(array[case when can_calls then 'calls' end, case when can_cycle then 'cycle' end,
          case when can_gann then 'gann' end, case when can_trap then 'trap' end,
          case when can_plan then 'plan' end, case when can_history then 'history' end,
          case when can_history and can_download then 'history_xl' end,
          case when can_longshort then 'longshort' end,
          case when can_decay then 'decay' end, case when can_updates then 'updates' end, case when can_planner then 'planner' end], null)
    end
    from members where lower(email) = my_email() limit 1), array[]::text[])
$$;

-- which page a private file belongs to. A file that is not listed here stays admin-only (for example the paper calls).
create or replace function public.page_of_file(p_name text) returns text
language sql immutable set search_path = public as $$
  select case
    when p_name = 'strategy_calls.json' then 'calls'
    when p_name in ('time_cycle.json','time_cycle.bin') then 'cycle'
    when p_name in ('gann.json','iv_cycle.json','iv_cycle.bin') then 'gann'
    when p_name = 'trapcheck.json' then 'trap'
    when p_name = 'plan.json' then 'plan'
    when p_name = 'long_short.json' then 'longshort'
    when p_name = 'next_decay.json' then 'decay'
    when p_name = 'business_updates.json' then 'updates'
    when p_name in ('planner.json','orb.json') then 'planner'
    when p_name like 'history/xl/%' then 'history_xl'       -- Excel files: History and Download ticks
    when p_name like 'history/%' then 'history'
  end
$$;
revoke execute on function public.my_pages(), public.page_of_file(text) from public, anon;
grant execute on function public.my_pages(), public.page_of_file(text) to authenticated;

-- one rule for all of them; it replaces the older rule of each page
drop policy if exists "owner: allowed members read strategy calls" on storage.objects;
drop policy if exists "owner: allowed members read time cycle" on storage.objects;
drop policy if exists "owner: allowed members read todays plan" on storage.objects;
drop policy if exists "owner: members read their pages" on storage.objects;
create policy "owner: members read their pages" on storage.objects
  for select to authenticated using (bucket_id = 'owner' and public.page_of_file(name) = any (public.my_pages()));

-- Ask AI (ask.html): on / off switch, limits and cost record. It stays OFF until the admin switches it on
-- (Admin page → "AI assistant"). The AI key is NOT stored here: it is a secret of the Edge Function "ask"
-- (supabase/functions/ask/index.ts).
create table if not exists public.ai_settings (
  id         int primary key default 1 check (id = 1),
  enabled    boolean not null default false,
  model      text not null default 'claude-haiku-5-5' check (model in ('claude-haiku-5-5','claude-sonnet-5-6','claude-opus-5-6')),
  per_member int not null default 15 check (per_member between 0 and 1000),   -- questions per member per day
  month_usd  numeric not null default 5 check (month_usd >= 0)                 -- no answers after this much in a month
);
insert into public.ai_settings (id) values (1) on conflict (id) do nothing;
alter table public.ai_settings enable row level security;
grant select, update on public.ai_settings to authenticated;
drop policy if exists "ai settings: admin" on public.ai_settings;
create policy "ai settings: admin" on public.ai_settings
  for all to authenticated using (public.is_admin()) with check (public.is_admin());

-- one line per question: who, when and what it cost. The question itself is not saved.
create table if not exists public.ai_usage (
  id    bigint generated always as identity primary key,
  email text not null,
  at    timestamptz not null default now(),
  usd   numeric not null default 0,
  done  boolean not null default false
);
create index if not exists ai_usage_at on public.ai_usage (at);
alter table public.ai_usage enable row level security;
grant select on public.ai_usage to authenticated;
grant select, update on public.ai_usage to service_role;
drop policy if exists "ai usage: admin reads" on public.ai_usage;
create policy "ai usage: admin reads" on public.ai_usage
  for select to authenticated using (public.is_admin());

-- called by the Edge Function with the member's own login before every answer: checks access, switch and limits and
-- books the question at a safe price, which the function then replaces with the real one
create or replace function public.ai_take() returns table(id bigint, model text, remaining int, err text)
language plpgsql security definer set search_path = public as $$
declare s ai_settings; used int; spent numeric; new_id bigint; adm boolean := public.is_admin();
        ist_day timestamptz := date_trunc('day', now() at time zone 'Asia/Kolkata') at time zone 'Asia/Kolkata';
        ist_mon timestamptz := date_trunc('month', now() at time zone 'Asia/Kolkata') at time zone 'Asia/Kolkata';
begin
  if not public.has_access() then return query select null::bigint, null::text, 0, 'access'; return; end if;
  select * into s from ai_settings where ai_settings.id = 1 for update;   -- one at a time, so two questions cannot pass one limit
  if not found or not s.enabled then return query select null::bigint, null::text, 0, 'off'; return; end if;
  select coalesce(sum(u.usd), 0) into spent from ai_usage u where u.at >= ist_mon;
  if spent >= s.month_usd then return query select null::bigint, null::text, 0, 'month'; return; end if;
  -- a question that failed does not count (one still running does)
  select count(*) into used from ai_usage u where u.email = my_email() and u.at >= ist_day
    and (u.done or u.at > now() - interval '3 minutes');
  if not adm and used >= s.per_member then return query select null::bigint, null::text, 0, 'day'; return; end if;
  insert into ai_usage (email, usd)
    values (my_email(), case s.model when 'claude-haiku-5-5' then 0.01 when 'claude-sonnet-5-6' then 0.10 else 0.20 end)
    returning ai_usage.id into new_id;
  return query select new_id, s.model, case when adm then null else s.per_member - used - 1 end, null::text;
end $$;
revoke execute on function public.ai_take() from public, anon;
grant execute on function public.ai_take() to authenticated;

create or replace function public.ai_on() returns boolean
language sql stable security definer set search_path = public as $$
  select public.has_access() and coalesce((select enabled from ai_settings where id = 1), false)
$$;
revoke execute on function public.ai_on() from public, anon;
grant execute on function public.ai_on() to authenticated;

-- the menu shows "Ask AI" to members only while it is on
drop function if exists public.my_access();
create function public.my_access() returns table(email text, plan text, expires_on date, ok boolean, can_dl boolean, can_calls boolean, ai boolean, can_iv boolean)
language sql stable security definer set search_path = public as $$
  select my_email(), m.plan, m.expires_on, public.has_access(), public.can_download(), 'calls' = any (public.my_pages()), public.ai_on(),
         public.has_access() and coalesce(m.can_iv_dl, false)
  from (select 1) x left join members m on lower(m.email) = my_email()
$$;
grant execute on function public.my_access() to authenticated;
