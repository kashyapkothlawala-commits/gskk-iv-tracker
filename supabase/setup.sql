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

-- (9 and 10 are now inside part 11)

-- 11) Private pages and Ask AI. One text for both: the Admin page copies it from docs/setup-pages.sql (keep the two the same).
--     Pages: Strategy Calls, Time Cycle, W.D. Gann Levels, Breakout Trap Check, Today's Plan, the 2008-2026
--     history, the Long-Short Trial and Next Month Decay. Each has its own tick on the Admin page and its own data; one tick never opens another page.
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

-- 12) Watchdog: a Telegram alert a few minutes after website data is NOT saved, even when GitHub is late or down.
--     It runs inside Supabase every minute (pg_cron), so it does not wait for GitHub's schedule. It only reads the
--     time each data file was last saved; it changes nothing. Run this part once, any time (safe to run again).
--     Then run the 2 lines at the end with YOUR Telegram bot token and chat id (the same as the GitHub secrets
--     TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID), and the test line: a "watchdog on" message comes on Telegram.
--     Alerts (each once a day, on NSE trading days):
--       IV slot     : 12 minutes after a slot (09:30 ... 15:25) its IV is not saved yet; ✅ when it comes late
--       Market Eye  : 09:25 to 15:25, not updated for 10 minutes
--       Daily prices: not saved by 17:15
--       Health check: the 08:00 GitHub check did not run by 09:15 (GitHub itself is late or down)
--       News        : not updated for 90 minutes (any day)
create extension if not exists pg_cron;
create extension if not exists pg_net;

-- settings, what was sent, and the NSE holidays (filled every day by collector/health.py). Nobody can read these
-- from the website: RLS is on with no rule; only the database itself and the GitHub secret key can.
create table if not exists public.wd_config (k text primary key, v text);
create table if not exists public.wd_sent (k text primary key, at timestamptz not null default now(), fixed boolean not null default false);
create table if not exists public.wd_holidays (d date primary key);
alter table public.wd_config enable row level security;
alter table public.wd_sent enable row level security;
alter table public.wd_holidays enable row level security;
insert into public.wd_config values ('repo', 'kashyapkothlawala-commits/gskk-iv-tracker') on conflict (k) do nothing;

create or replace function public.wd_send(msg text) returns void
language plpgsql security definer set search_path = public as $$
declare tok text; chat text;
begin
  select v into tok from wd_config where k = 'tg_token';
  select v into chat from wd_config where k = 'tg_chat';
  if coalesce(tok, '') = '' or coalesce(chat, '') = '' then return; end if;
  perform net.http_post(
    url := 'https://api.telegram.org/bot' || regexp_replace(tok, '^bot', '', 'i') || '/sendMessage',
    body := jsonb_build_object('chat_id', chat, 'text', '⏰ GSKK VolEdge: ' || msg, 'disable_web_page_preview', true));
end $$;

-- send once per key (a key holds the day, so each problem comes once a day)
create or replace function public.wd_once(key text, msg text) returns void
language plpgsql security definer set search_path = public as $$
begin
  insert into wd_sent (k) values (key) on conflict (k) do nothing;
  if found then perform wd_send(msg); end if;
end $$;

-- when the data was last saved (time of the file in the private bucket)
create or replace function public.wd_saved(file text) returns timestamptz
language sql stable security definer set search_path = public, storage as $$
  select coalesce(updated_at, created_at) from storage.objects where bucket_id = 'data' and name = file
$$;

drop function if exists public.wd_check();
-- test_at: only for a test ("what would it send at this time"); the schedule calls it without
create or replace function public.wd_check(test_at timestamptz default null) returns void
language plpgsql security definer set search_path = public as $$
declare
  nw timestamptz := coalesce(test_at, now());
  ist timestamp := nw at time zone 'Asia/Kolkata';
  today date := ist::date;
  m int := extract(hour from ist)::int * 60 + extract(minute from ist)::int;
  trading boolean := extract(isodow from ist) < 6 and not exists (select 1 from wd_holidays where d = today);
  runs text := 'https://github.com/' || coalesce((select v from wd_config where k = 'repo'), '') || '/actions';
  s text; sm int; due timestamptz; t timestamptz;
begin
  insert into wd_config values ('last_run', now()::text) on conflict (k) do update set v = excluded.v;
  delete from wd_sent where at < nw - interval '10 days';
  -- news runs every hour, every day
  t := wd_saved('news.json');
  if t is null or t < nw - interval '90 minutes' then
    perform wd_once('news:' || today, 'News ' || coalesce(round(extract(epoch from nw - t) / 60) || ' minute', 'ghana samay') ||
      ' thi update nathi thai. GitHub par "News" run juo: ' || runs);
  end if;
  if not trading then return; end if;
  -- IV: every slot, 12 minutes after its time
  t := wd_saved('sym/NIFTY.json');
  foreach s in array array['09:30', '10:30', '11:30', '12:00', '12:30', '13:30', '14:30', '15:25'] loop
    sm := split_part(s, ':', 1)::int * 60 + split_part(s, ':', 2)::int;
    due := (today + s::time) at time zone 'Asia/Kolkata';
    if m >= sm + 12 and m < sm + 60 and (t is null or t < due) then
      perform wd_once('iv:' || today || ' ' || s, s || ' ni IV haju save nathi thai (' || to_char(ist, 'HH24:MI') ||
        '). GitHub no run modo chhe ke atakyo chhe. 15 minute ma save na thay to aa slot chhuti jase. Actions juo: ' || runs);
    elsif t >= due and exists (select 1 from wd_sent where k = 'iv:' || today || ' ' || s and not fixed) then
      update wd_sent set fixed = true where k = 'iv:' || today || ' ' || s;
      perform wd_send('✅ ' || s || ' ni IV have save thai gai (' || to_char(t at time zone 'Asia/Kolkata', 'HH24:MI') || ').');
    end if;
  end loop;
  -- Market Eye
  t := wd_saved('live_eye_d.json');
  if m between 9 * 60 + 25 and 15 * 60 + 25 and (t is null or t < nw - interval '10 minutes') then
    perform wd_once('eye:' || today, 'Market Eye ' || coalesce(round(extract(epoch from nw - t) / 60) || ' minute', 'aaje') ||
      ' thi update nathi thayu. GitHub par "Live news and Market Eye" juo (Oracle server hoy to te pan): ' || runs);
  end if;
  -- daily prices (the 16:00 run)
  t := wd_saved('px/NIFTY.json');
  if m >= 17 * 60 + 15 and (t is null or t < (today + time '15:30') at time zone 'Asia/Kolkata') then
    perform wd_once('px:' || today, 'Aaj na daily bhav 17:15 sudhi save nathi thaya. GitHub par "Daily prices, results, analytics" juo: ' || runs);
  end if;
  -- the morning health check is the sign that GitHub runs at all
  t := wd_saved('health.json');
  if m >= 9 * 60 + 15 and (t is null or t < today::timestamp at time zone 'Asia/Kolkata') then
    perform wd_once('health:' || today, 'Savar no Health check 09:15 sudhi nathi chalyo: GitHub no schedule modo ke bandh chhe. ' ||
      'githubstatus.com ane ' || runs || ' juo.');
  end if;
end $$;

-- only the database runs these, never the website
revoke execute on function public.wd_send(text), public.wd_once(text, text), public.wd_saved(text), public.wd_check(timestamptz) from public, anon, authenticated;

select cron.unschedule(jobid) from cron.job where jobname = 'gskk-watchdog';
select cron.schedule('gskk-watchdog', '* * * * *', 'select public.wd_check()');

-- YOUR Telegram details (same as the GitHub secrets), then the test line:
-- insert into public.wd_config values ('tg_token', 'PASTE-BOT-TOKEN'), ('tg_chat', 'PASTE-CHAT-ID') on conflict (k) do update set v = excluded.v;
-- select public.wd_send('watchdog on: data save alerts every minute from Supabase');
