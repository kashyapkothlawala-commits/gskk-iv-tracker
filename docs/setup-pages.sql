-- GSKK VolEdge: one setup for the rights of all private pages (same as part 11 of supabase/setup.sql).
-- Supabase → SQL Editor → paste → Run. Safe to run again: ticks already given stay.
alter table public.members
  add column if not exists can_calls   boolean not null default false,
  add column if not exists can_cycle   boolean not null default false,
  add column if not exists can_gann    boolean not null default false,
  add column if not exists can_trap    boolean not null default false,
  add column if not exists can_plan    boolean not null default false,
  add column if not exists can_history boolean not null default false,
  add column if not exists can_longshort boolean not null default false,
  add column if not exists can_planner boolean not null default false,
  add column if not exists can_download boolean not null default false;   -- Excel files need this tick too (part 5)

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
      when plan = 'admin' then array['calls','cycle','gann','trap','plan','history','history_xl','longshort','planner']
      when plan in ('free','paid') and (expires_on is null or expires_on >= (now() at time zone 'Asia/Kolkata')::date)
        then array_remove(array[case when can_calls then 'calls' end, case when can_cycle then 'cycle' end,
          case when can_gann then 'gann' end, case when can_trap then 'trap' end,
          case when can_plan then 'plan' end, case when can_history then 'history' end,
          case when can_history and can_download then 'history_xl' end,
          case when can_longshort then 'longshort' end, case when can_planner then 'planner' end], null)
    end
    from members where lower(email) = my_email() limit 1), array[]::text[])
$$;

-- which page a private file belongs to. A file that is not listed here stays admin-only (for example the paper calls).
create or replace function public.page_of_file(p_name text) returns text
language sql immutable set search_path = public as $$
  select case
    when p_name = 'strategy_calls.json' then 'calls'
    when p_name in ('time_cycle.json','time_cycle.bin') then 'cycle'
    when p_name = 'gann.json' then 'gann'
    when p_name = 'trapcheck.json' then 'trap'
    when p_name = 'plan.json' then 'plan'
    when p_name = 'long_short.json' then 'longshort'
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
