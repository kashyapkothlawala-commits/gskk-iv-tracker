-- GSKK VolEdge: rights for Today's Plan (same as part 12 of supabase/setup.sql). Run once in Supabase → SQL Editor.
alter table public.members add column if not exists can_plan boolean not null default false;

create or replace function public.can_see_plan() returns boolean
language sql stable security definer set search_path = public as $$
  select exists (
    select 1 from members
    where lower(email) = my_email()
      and (plan = 'admin' or (plan in ('free','paid') and can_plan
           and (expires_on is null or expires_on >= (now() at time zone 'Asia/Kolkata')::date)))
  )
$$;
revoke execute on function public.can_see_plan() from public, anon;
grant execute on function public.can_see_plan() to authenticated;

-- these members can read only the Today's Plan file of the private bucket, nothing else in it
drop policy if exists "owner: allowed members read todays plan" on storage.objects;
create policy "owner: allowed members read todays plan" on storage.objects
  for select to authenticated using (bucket_id = 'owner' and name = 'plan.json' and public.can_see_plan());
