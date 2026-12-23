-- GSKK VolEdge: login + free/paid access. Run once in Supabase → SQL Editor.
-- 1) Members: who may open the website, with plan and expiry.
create table if not exists public.members (
  email      text primary key,
  plan       text not null default 'free' check (plan in ('free','paid','admin','blocked')),
  expires_on date,                       -- null = never expires
  note       text,
  amount     numeric,                    -- paid amount (for your records)
  added_on   timestamptz not null default now()
);
alter table public.members enable row level security;
grant select, insert, update, delete on public.members to authenticated;

-- current user's email from the login token
create or replace function public.my_email() returns text
language sql stable as $$ select lower(coalesce(auth.jwt() ->> 'email', '')) $$;

create or replace function public.is_admin() returns boolean
language sql stable security definer set search_path = public as $$
  select exists (select 1 from members where lower(email) = my_email() and plan = 'admin')
$$;

create or replace function public.has_access() returns boolean
language sql stable security definer set search_path = public as $$
  select exists (
    select 1 from members
    where lower(email) = my_email()
      and plan in ('free','paid','admin')
      and (expires_on is null or expires_on >= (now() at time zone 'Asia/Kolkata')::date)
  )
$$;

-- what the website shows to a logged-in user about their own access
create or replace function public.my_access() returns table(email text, plan text, expires_on date, ok boolean)
language sql stable security definer set search_path = public as $$
  select my_email(), m.plan, m.expires_on, public.has_access()
  from (select 1) x left join members m on lower(m.email) = my_email()
$$;

drop policy if exists "members: read own or admin" on public.members;
create policy "members: read own or admin" on public.members
  for select to authenticated using (lower(email) = my_email() or is_admin());
drop policy if exists "members: admin writes" on public.members;
create policy "members: admin writes" on public.members
  for all to authenticated using (is_admin()) with check (is_admin());

grant execute on function public.my_email(), public.is_admin(), public.has_access(), public.my_access() to authenticated;

-- 2) Private storage bucket for all website data
insert into storage.buckets (id, name, public) values ('data', 'data', false)
  on conflict (id) do update set public = false;
drop policy if exists "data: members can read" on storage.objects;
create policy "data: members can read" on storage.objects
  for select to authenticated using (bucket_id = 'data' and public.has_access());
-- (the GitHub collector uploads with the secret key, which bypasses these rules)

-- 3) YOU are the admin. Change the email below to your login email, then run.
insert into public.members (email, plan, note) values (lower('YOUR_EMAIL@gmail.com'), 'admin', 'owner')
  on conflict (email) do update set plan = 'admin';

-- 4) Admin upload of an old Excel (Admin page -> "Upload old Excel"). Run this part once, any time.
--    Only admins can upload, and only into the uploads/ folder. The daily run imports the file and deletes it.
drop policy if exists "data: admin uploads" on storage.objects;
create policy "data: admin uploads" on storage.objects
  for insert to authenticated with check (bucket_id = 'data' and name like 'uploads/%' and public.is_admin());
drop policy if exists "data: admin replaces uploads" on storage.objects;
create policy "data: admin replaces uploads" on storage.objects
  for update to authenticated using (bucket_id = 'data' and name like 'uploads/%' and public.is_admin());

-- 5) Downloads (Excel / CSV) only for the admin and for members you allow (Admin page -> "Download" tick).
--    Everyone with access still sees the data on the website. Run this part once, any time.
alter table public.members add column if not exists can_download boolean not null default false;

create or replace function public.can_download() returns boolean
language sql stable security definer set search_path = public as $$
  select exists (
    select 1 from members
    where lower(email) = my_email()
      and (plan = 'admin' or (plan in ('free','paid') and can_download
           and (expires_on is null or expires_on >= (now() at time zone 'Asia/Kolkata')::date)))
  )
$$;

drop function if exists public.my_access();
create function public.my_access() returns table(email text, plan text, expires_on date, ok boolean, can_dl boolean)
language sql stable security definer set search_path = public as $$
  select my_email(), m.plan, m.expires_on, public.has_access(), public.can_download()
  from (select 1) x left join members m on lower(m.email) = my_email()
$$;
grant execute on function public.my_access(), public.can_download() to authenticated;

-- the Excel files (sheets/) only for those allowed to download; uploads/ only for admins
drop policy if exists "data: members can read" on storage.objects;
create policy "data: members can read" on storage.objects
  for select to authenticated using (
    bucket_id = 'data' and public.has_access()
    and (name not like 'sheets/%' or public.can_download())
    and (name not like 'uploads/%' or public.is_admin()));

-- 6) New account needs full name + a valid Indian mobile number, and no throw-away email. Run this part once, any time.
--    The website checks this too; this rule makes sure nobody skips it. The Admin page then shows every sign-up
--    with name, mobile and whether the email is confirmed (Supabase → Authentication → Sign In / Providers →
--    Email → "Confirm email" must be ON, so a fake email can never log in).
create or replace function public.check_signup() returns trigger
language plpgsql security definer set search_path = public as $$
declare m text := coalesce(new.raw_user_meta_data ->> 'mobile', '');
        n text := btrim(coalesce(new.raw_user_meta_data ->> 'name', ''));
        d text := lower(split_part(coalesce(new.email, ''), '@', 2));
begin
  if exists (select 1 from members where lower(email) = lower(new.email)) then return new; end if;  -- people you added yourself
  if m !~ '^[6-9][0-9]{9}$' then raise exception 'mobile number required'; end if;
  if length(n) < 3 then raise exception 'full name required'; end if;
  if d ~ '(^|\.)(mailinator|yopmail|guerrillamail|sharklasers|10minutemail|tempmail|temp-mail|tempmailo|trashmail|getnada|maildrop|dispostable|fakeinbox|throwawaymail|mohmal|emailondeck|mintemail|mailnesia|spamgourmet|tempinbox|burnermail|moakt|tempr|discard|minuteinbox|example)\.'
    then raise exception 'temporary email not allowed'; end if;
  return new;
end $$;
drop trigger if exists check_signup on auth.users;
create trigger check_signup before insert on auth.users for each row execute function public.check_signup();

-- Admin page list: everyone who signed up, with name, mobile and email-confirmed status (admins only)
create or replace function public.admin_signups()
returns table(email text, name text, mobile text, confirmed boolean, signed_up timestamptz, last_login timestamptz)
language sql stable security definer set search_path = public, auth as $$
  select lower(u.email)::text, (u.raw_user_meta_data ->> 'name')::text, (u.raw_user_meta_data ->> 'mobile')::text,
         u.email_confirmed_at is not null, u.created_at, u.last_sign_in_at
  from auth.users u where public.is_admin() order by u.created_at desc
$$;
revoke execute on function public.admin_signups() from public, anon;
grant execute on function public.admin_signups() to authenticated;

-- 7) Admin page → New sign-ups → "Remove": deletes a sign-up that you do not want (for example one that
--    never confirmed the email). Only admins, and never someone who is in the members list. Run once, any time.
create or replace function public.admin_remove_signup(p_email text) returns void
language plpgsql security definer set search_path = public, auth as $$
begin
  if not public.is_admin() then raise exception 'admins only'; end if;
  if exists (select 1 from members where lower(email) = lower(p_email)) then
    raise exception 'this email is a member; remove it from the members list first';
  end if;
  delete from auth.users where lower(email) = lower(p_email);
end $$;
revoke execute on function public.admin_remove_signup(text) from public, anon;
grant execute on function public.admin_remove_signup(text) to authenticated;

-- 8) Paper calls (IV Signals page → "Paper calls" tab): a separate private bucket that only admins can read.
--    Members cannot open this data even with a direct link. Run this part once, any time.
insert into storage.buckets (id, name, public) values ('owner', 'owner', false)
  on conflict (id) do update set public = false;
drop policy if exists "owner: admin reads" on storage.objects;
create policy "owner: admin reads" on storage.objects
  for select to authenticated using (bucket_id = 'owner' and public.is_admin());

-- 9) Strategy calls: only for the admin and for the members the admin allows (Admin page → "Strategy Calls" tick).
--    Needs parts 5 and 8. Run this part once, any time. Taking the tick away stops the member at once.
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
