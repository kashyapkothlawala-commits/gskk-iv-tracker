-- GSKK VolEdge: rights for Strategy Calls (same as part 9 of supabase/setup.sql). Run once in Supabase → SQL Editor.
alter table public.members add column if not exists can_calls boolean not null default false;

create or replace function public.can_see_calls() returns boolean
language sql stable security definer set search_path = public as $$
  select exists (
    select 1 from members
    where lower(email) = my_email()
      and (plan = 'admin' or (plan in ('free','paid') and can_calls
           and (expires_on is null or expires_on >= (now() at time zone 'Asia/Kolkata')::date)))
  )
$$;

drop function if exists public.my_access();
create function public.my_access() returns table(email text, plan text, expires_on date, ok boolean, can_dl boolean, can_calls boolean)
language sql stable security definer set search_path = public as $$
  select my_email(), m.plan, m.expires_on, public.has_access(), public.can_download(), public.can_see_calls()
  from (select 1) x left join members m on lower(m.email) = my_email()
$$;
grant execute on function public.my_access(), public.can_see_calls() to authenticated;

-- these members can read this one file of the private bucket, nothing else in it
drop policy if exists "owner: allowed members read strategy calls" on storage.objects;
create policy "owner: allowed members read strategy calls" on storage.objects
  for select to authenticated using (bucket_id = 'owner' and name = 'strategy_calls.json' and public.can_see_calls());
