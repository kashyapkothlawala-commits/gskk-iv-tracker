-- GSKK VolEdge: rights for Time Cycle (same as part 11 of supabase/setup.sql). Run once in Supabase → SQL Editor.
alter table public.members add column if not exists can_cycle boolean not null default false;

create or replace function public.can_see_cycle() returns boolean
language sql stable security definer set search_path = public as $$
  select exists (
    select 1 from members
    where lower(email) = my_email()
      and (plan = 'admin' or (plan in ('free','paid') and can_cycle
           and (expires_on is null or expires_on >= (now() at time zone 'Asia/Kolkata')::date)))
  )
$$;
revoke execute on function public.can_see_cycle() from public, anon;
grant execute on function public.can_see_cycle() to authenticated;

-- these members can read only the two Time Cycle files of the private bucket, nothing else in it
drop policy if exists "owner: allowed members read time cycle" on storage.objects;
create policy "owner: allowed members read time cycle" on storage.objects
  for select to authenticated using (bucket_id = 'owner' and name in ('time_cycle.json','time_cycle.bin') and public.can_see_cycle());
