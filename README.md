# GSKK VolEdge · NSE F&O ATM IV Tracker

Darek trading day e 9:30, 10:30, 11:30, 12:30, 1:30, 2:30 ane 3:25 (IST) vagye
badhi NSE F&O scripts ni **ATM IV** (current month, CE ane PE nu average) Angel One SmartAPI
mathi laine save kare chhe. Website GitHub Pages par free chale chhe.

## Folder
- `docs/` — website (`index.html`) ane data (`docs/data/sym/<SCRIPT>.json`, `docs/data/latest.json`)
- `collector/fetch_iv.py` — Angel One mathi IV lave chhe
- `collector/build_summary.py` — website ni main table banave chhe
- `tools/import_excel.py` — juni Excel ("VOL DATA" sheet) no data ek vaar import karva
- `data/results.csv` — result dates (aa file edit karine navi result date nakho)
- `data/moves.csv`, `data/sectors.csv` — Excel mathi lidhela move ane sector

## Ek vaar setup
1. Angel One SmartAPI ma "Trading API" app banavo ane **API Key** lo.
2. Angel One ma TOTP enable karo: authenticator QR niche je **secret code** dekhay e copy karo.
3. GitHub repo ma **Settings → Secrets and variables → Actions → New repository secret** ma aa 4 nakho:
   - `ANGEL_API_KEY`
   - `ANGEL_CLIENT_CODE` (tamaro Angel client ID)
   - `ANGEL_PIN` (login PIN)
   - `ANGEL_TOTP_SECRET` (TOTP secret)
   Aa values kyarey chat, email ke code ma na lakhvi. GitHub ene encrypted rakhe chhe, ane koi ne pachhi dekhati nathi.
4. **Settings → Pages**: Source = "Deploy from a branch", Branch = `main`, folder = `/docs`.
5. **Actions → Collect ATM IV → Run workflow** (force = true) thi ek test run karo.

## Setting
- Expiry niyam (Excel jevo j): expiry na chhella 5 trading days ma current ane next month banne ni IV save thay chhe. Expiry na divase current month ni IV nathi levati, fakt next month ni. 5 divas badalva hoy to workflow ma `NEXT_DAYS` env set karo.
- Result date badalvi hoy to `data/results.csv` edit karo.

## Login ane free/paid access (Supabase)
1. https://supabase.com par free account ane navo project banavo (Region: Mumbai).
2. Project → **SQL Editor** ma `supabase/setup.sql` paste karo, chhelli line ma `YOUR_EMAIL@gmail.com` ni jagya e tamaro email lakho, ane **Run** karo.
3. Project → **Authentication → Sign In / Providers → Email**: "Confirm email" bandh karo (free email limit ochhi chhe; access to admin j aape chhe).
4. Project → **Settings → API Keys**: 
   - *Project URL* ane *Publishable key* → `docs/config.js` ma (aa public hoy to vandho nathi).
   - *Secret key* → GitHub Secrets ma `SUPABASE_SECRET_KEY`, ane Project URL → `SUPABASE_URL`. Secret key kyarey bije na mukvi.
5. Website par tamara email thi "Navu account" banavo. Admin page: `admin.html`.

## Trap ane News Alerts (`alerts.html`)
- **Trap alerts** (`collector/build_traps.py`, darek IV run pachhi ane sanje daily run pachhi): bull/bear trap (20 divas na high/low thi fail breakout), gap trap, stop-loss hunt (lambi wick), volume pan move nahi, panic day, squeeze, intraday trap (kalak na bhav), IV vadhi pan bhav sthir (news ni dharana), result najik, VIX jump, expiry. Niyam `collector/alerts_lib.py` ma lakhela chhe.
- **News + duniya na market** (`collector/fetch_news.py`, workflow *News, global markets and alerts*): market time ma dar 15 minute, baki kalake. Yahoo Finance (Nifty, Bank Nifty, Fin Nifty, Midcap, Sensex, VIX, US, Asia, crude, rupee), market news RSS feeds, NSE F&O ban list. Risk score 0-100 badha page par upar dekhay chhe jyare "Savdhan" ke vadhare hoy.
- **Event calendar**: `data/events.csv` ma navi date (Fed, RBI, Budget...) umero. Expiry dates aapo-aap umeray chhe.
- Company na biji naam thi news match karva: `data/news_aliases.csv`.
- Aa alerts chetavni chhe, kharid-vechan ni salah nathi. Paisa lai ne signal/salah aapvi hoy to SEBI registration (RA/IA) jaruri chhe.
