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

-- (the storage rule for the calls is in part 11)

-- 10) AI assistant (ask.html): on / off switch, limits and cost record. Needs part 9. Run this part once, any time.
--     It stays OFF until the admin switches it on (Admin page → "AI assistant"). The AI key is NOT stored here: it is
--     a secret of the Edge Function "ask" (supabase/functions/ask/index.ts).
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
create function public.my_access() returns table(email text, plan text, expires_on date, ok boolean, can_dl boolean, can_calls boolean, ai boolean)
language sql stable security definer set search_path = public as $$
  select my_email(), m.plan, m.expires_on, public.has_access(), public.can_download(), public.can_see_calls(), public.ai_on()
  from (select 1) x left join members m on lower(m.email) = my_email()
$$;
grant execute on function public.my_access() to authenticated;

-- 11) Private pages: Strategy Calls, Time Cycle, W.D. Gann Levels, Breakout Trap Check, Today's Plan, the 2008-2026
--     history, the Long-Short Trial and the Trade Planner. Each has its own tick on the Admin page and its own data; one tick never opens another page.
--     Needs part 1 only. Safe to run again, any time: ticks already given stay. Taking a tick away stops the member at once.
--     A new private page: add its column, its name in my_pages() and its file in page_of_file().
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
