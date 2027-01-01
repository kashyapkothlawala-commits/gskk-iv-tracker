# GSKK VolEdge · NSE F&O ATM IV Tracker

Darek trading day e 9:30, 10:30, 11:30, 12:00, 12:30, 1:30, 2:30 ane 3:25 (IST) vagye
badhi NSE F&O scripts ni **ATM IV** (current month, CE ane PE nu average) Angel One SmartAPI
mathi laine save kare chhe. Website GitHub Pages par free chale chhe.

## Folder
- `docs/` — website (`index.html`) ane data (`docs/data/sym/<SCRIPT>.json`, `docs/data/latest.json`)
- `collector/fetch_iv.py` — Angel One mathi IV lave chhe
- `collector/build_summary.py` — website ni main table banave chhe
- `tools/import_excel.py` — juni Excel ("VOL DATA" sheet) no data ek vaar import karva
- `data/results.csv` — result dates (aa file edit karine navi result date nakho)
- `data/results_bse.csv` — BSE parthi result dates (aavnara board meeting + filed results), daily run update kare chhe
- `data/bse_map.csv` — F&O script ↔ BSE scrip code. Koi script khoti match thay to eni line sudhari ne `source` = `manual` lakho
- `data/moves.csv`, `data/sectors.csv` — Excel mathi lidhela move ane sector
- `data/sectors_extra.csv` — Excel ma sector vagar na navi F&O scripts na sector (badalvu hoy to aa file edit karo)
- `docs/new_fo.csv` — F&O ma navi aaveli scripts ane tarikh. NSE ni list badlay etle `fetch_news.py` aapo-aap umere chhe; website 5 trading divas highlight kare chhe (`NEWFO_DAYS`, `docs/common.js`)
- `data/sector_moves.csv` — sector prmane roj ni average movement, 2011 thi (darek sanje aapo-aap update thay, Excel ma khule)

## F&O mathi nikli gayeli scripts (historical data)
- `data/fo_names.csv` (NSE ni F&O list, `fetch_news.py` aapo-aap update kare) ma je script nathi te dashboard, scanner, Movement, Results, alerts ane bija roj na page ma nathi aavti. Niyam ek j jagyae: `in_fo()`, `collector/build_analytics.py`.
- Teno juno data bhusato nathi: `sym/` ane `px/` ni file jem chhe tem rahe. VOL, JODI, Movement sheet par **Historical** pasand karo; badhi Excel ma **HISTORICAL** tab. Backtest pan aa data vapre chhe.
- Script F&O ma pachhi aave to aapo-aap pachhi chalu thay, juna data sathe. NSE ni list adhuri aave (40 thi vadhu script ek sathe gayab) to juni list j vapray chhe.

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

## Page no kram (darek member no potano)
- Menu ma niche **Arrange pages** (My Profile par pan): page khenchi ne ke tir thi gothvo ane Save. Kram member na login account ma rahe chhe (`user_metadata.nav_order`), etle tena badha device par aave ane bija koi nu menu badlatu nathi. Supabase ma kai Run karvanu nathi.
- Navu page umeray to te juna kram ma potani mul jagya pachhi aapo-aap aave chhe. Code: `NAVO`, `docs/common.js`.

## Option tools (Straddle, Strategy, Option Chain, OI Buildup)
- **Straddle chart** (`straddle.html`): darek script nu ATM CE+PE premium darek slot e, bhav sathe chart, aaj no ane gaikal sathe ferfar, ane bhav ± straddle range.
- **Strategy builder** (`strategy.html`): legs (Buy/Sell, CE/PE/FUT, strike, lot, premium) nakho ke taiyar strategy pasand karo. Expiry ane koi pan divas no payoff graph, max profit/loss, breakeven, nafa ni sambhavna ane greeks. Premium aapni IV parthi Black-Scholes thi; sacho bhav type kari shakay. Lot size ane strike gap `docs/data/contracts.json` mathi (IV run banave chhe).
- **Option chain** (`chain.html`) ane **OI buildup** (`oi.html`): `collector/oi_snapshot.py` darek IV slot e ATM ni banne baju 15 strike na OI, volume, LTP ane current month future no bhav/OI Angel thi le chhe. PCR, max pain, support/resistance, long/short buildup, short covering, long unwinding, top gainers/losers ane unusual option volume. OI ferfar gaikal na chhella snapshot sathe (pehla divase khali). Aa bhag fail thay to pan IV save thay j chhe. `OI_STRIKES` ane `OI_GAP_SEC` env thi badlay.

## F&O ban % (Alerts page, Ban tab)
- Ban list ane bandh % NSE ni official file mathi (`fo_secban.csv`, `combineoi`). NSE ni list ma hoy e j script "ban ma" ganay.
- Live % andaj chhe: NSE nu gaikal nu bandh % + 0.82 × stock future OI no ferfar ÷ MWPL (`live_pct`, `collector/fetch_news.py`). Future OI Angel One thi dar 3 minute. Option OI ganvu nahi: expiry pachhi e % ne khotu vadhare chhe.

## GEX / VEX scanner (`gex.html`)
- `collector/build_gex.py` (darek IV run pachhi) option chain snapshot na OI ane IV parthi darek strike nu gamma ane vega gani `docs/data/gex.json` banave chhe.
- **GEX** = gamma × OI × bhav² × 1 % (₹ Cr, bhav 1 % chale tyare). **VEX** = vega × OI (₹ Cr, IV 1 point badlay tyare). Net ma call plus ane put minus: dealer call long ane put short chhe evi dharana, etle sign **andaj** chhe. Motu gamma strike call + put bhega kari ne chhe.
- Fakt chalu mahina ni expiry, ATM ni banne baju 10 strike. NIFTY weekly gana ma nathi.

## FII / DII activity (`fii.html`, badha members mate)
- `collector/fii_dii.py`, workflow *FII and DII activity* (sanje 18:50, 20:20, 22:20 ane bija divase savare 8:10): NSE ni participant-wise OI file (FII, DII, Pro, Client; pehla run ma 2 varsh) ane cash market ni FII / DII kharidi-vechan `docs/data/fii.json` ma.
- NSE cash no **fakt chhello divas** aape chhe, etle cash no itihas pehla run thi sharu thay chhe. File vanchi na shakay to run atke chhe, jethi juno itihas bhusay nahi.
- Position hakikat chhe; "Looks like" fakt andaj chhe, karan ke koi fund strategy jaher kartu nathi. "After" table: NIFTY bija divas na open thi 5 ma trading divas na close sudhi.
- Hathe chalavvu: *Actions → FII and DII activity → Run workflow* (dry_run = kai save nahi).

## Aajno Plan (`plan.html`: admin + jene adhikar aapo e member)
- Ek najar ma aaj no jawab: hedge sathe option vechvano divas chhe ke door rehvano, shu talvu, sauthi mongha / sasta option, ane aavta result no option bhav juna move sathe.
- Mood = badha shant sher ma (IV no dharelo move ÷ 20 divas no kharekhar move) ni vachche ni kimat: 1.15+ lilu, 1.00-1.15 pilu, 1.00 thi niche lal. Expiry najik hoy to aavta mahina ni IV. VIX ane FII test ma kaam na aavya, etle vaprata nathi.
- `collector/build_plan.py` darek IV run ane daily run ma `plan.json` khangi bucket `owner` ma muke chhe (badha member vanchi shake teva `data` bucket ma nahi). Turant: *Actions → Build IV signals → Run workflow*.
- **Member ne adhikar aapva**: ek vaar Supabase → SQL Editor ma `supabase/setup.sql` no bhag 11 Run karo (badha private page mate ek j setup), pachhi Admin page par "Today's Plan" tick karo. Tick kadho etle tarat bandh. Page, menu, guide ane "Ask AI" no free jawab tick vagar na member ne nahi dekhay.
- "Shu karvanu" ane "Trade" no bhag Strategy Calls ni file mathi aave chhe: teno adhikar alag chhe, etle fakt Plan no tick hoy to call nahi dekhay.
- Test: `python collector/backtest_plan.py` (pandas joie) NSE bhavcopy na **sacha option bhav** (2022 thi) par. Navo test chalavo to aankda `STATS` ma nakho.

## Breakout Trap Check (`trapcheck.html`: admin + jene adhikar aapo e member)
- Chhella 5 divas na breakout (20 divas na high upar / low niche bandh) mate: aava breakout mathi ketla % 5 divas ma pachha level ni andar bandh thaya. Ane darek script ni aagla trading divas ni range.
- **Test (NSE 2020-26, `tools/backtest_trapcheck.py`)**: shakyata 2020-23 parthi nakki kari, 2024-26 ma lagbhag e j rahi. Range ni had 2024-26 ma 80 % divas taki. Volume, delivery ane OI umerva thi khas faydo na thayo. Breakout ni sami trade ma kharch pachhi nafo nathi, etle page par buy / sell signal nathi.
- Data khangi bucket `owner` ma `trapcheck.json`. Adhikar: Admin page par "Breakout Trap Check" tick. Roj daily run ma bane chhe. Turant: *Actions → Build Trap Check → Run workflow*.

## Support / Resistance (`mtf.html`: badha member mate)
- **GSKK MTF SMART PIVOT ENGINE**, folder `mtf/`: Hourly, 75 minute, 4 hour, Daily, Weekly, Monthly na pivot, CPR, volume profile, VWAP, swing, ATR level ane temna zone. Level fakt puri thayeli candle parthi, aakho aaglo divas badlata nathi.
- `bars.py` 5 minute candle Angel mathi (khangi bucket `owner`, `mtf5m/<quarter>.tar`), `engine.py` badhi gantri, `build.py` page no data (bucket `data`: `mtf.json.gz`, `mtf/<SCRIPT>.json.gz`), `backtest.py` + `report.py` test, `test_engine.py` tapas ("level badlay nahi" pan).
- Workflow *MTF pivot engine* (18:50 IST). Test fari karva: **Run workflow** ma backtest tick. Juna data mate *MTF pivot history*.
- Test nu parinam (2021-2027, 226 script): level random bhav karta sara nathi, uncho score pan nahi. Page par nu lakhan `mtf/verdict.json` ma chhe.
- Chart: TradingView Lightweight Charts (Apache 2.0, `docs/lightweight-charts.js`); chart par nu TradingView nu nishan kadhvu nahi.

## Trade Planner (`planner.html`: admin + jene adhikar aapo e member)
- Ek stock (future ke te j divas na share) no plan: entry, SL, target ane vadhuma vadhu ketlu nuksan nakho, etle ketla lot, kharch pachhi nafo / nuksan, ane 3:15 sudhi ma pehla target ke SL aavvani shakyata. **Koi order mukato nathi.**
- Shakyata = bhav ni koi disha nathi evu mani ne (random walk), stock ni 14 divas ni sarerash range parthi. Kharch: Angel One ni price list (`cost()` page ma; dar badlay to tya badlo).
- 9:30 breakout yaadi: `collector/orb.py`, Market Eye na bhav parthi (`live_feed.py` / `live_stream.py`), `orb.json`. 9:30 e run chalu na hoy to range Angel ni 5 minute candle parthi. `collector/build_planner.py` roj `planner.json` banave chhe. Turant: *Actions → Build Trade Planner → Run workflow*.
- Data khangi bucket `owner` ma. Adhikar: Admin page par "Trade Planner" tick (pehla `setup.sql` no bhag 11 fari ek vaar Run karvo pade).
- **Juna divas ni tapas**: chhella 5 trading divas mathi ek pasand karo: aagla divas na bandh sudhi na data thi plan, ane e divas ni 5 minute candle parthi target aavyo ke SL vagyo. `collector/planner_days.py` (workflow *Trade Planner results*, 17:05 ane 20:55 IST) candle Angel mathi lai `planner_days.json` ma muke, `build_planner.py` tene `planner.json` ma nakhe. Page nu `sim()` ane `tools/backtest_orb.py` na niyam ek j chhe: ek badlo to banne badlo.
- **Test (random 60 F&O stock, 2021-2026, `tools/backtest_orb.py`, workflow *ORB backtest*)**: range ni dhar par entry, sameni dhar par SL, 2x target, 3:15 e bandh: kharch pachhi ₹1 lakh na trade par sarerash 2021-23 ma +₹36, 2024-26 ma +₹24 (2026 ma -₹6), slippage ganya vagar. SL range ni vachche hoy to nuksan. Etle breakout par bharoso na karvo.
- Shakyata na aankda (`LEFT`, `SPREAD` page ma) 2021-23 par besadya, 2024-26 par tapasya: page na % ane kharekhar thayela % ma vadhu ma vadhu 4 no farak. Test ma aaj ni F&O yaadi na j stock chhe, etle yaadi mathi nikli gayela stock nathi.

## Long-Short Trial (`longshort.html`: admin + jene adhikar aapo e member)
- Medallion jevo vichar: 41 nabla sanket (bhav, volume, OI, option) ek model ma bhega kari F&O stock ne aagla 5 trading divas mate kram aape. Dar 5 divase 10 long + 10 short stock future, **fakt paper**, 13 yaadi (aashare 3 mahina).
- `collector/long_short.py`, workflow *Long-Short Trial* (sanje 19:50, 21:40, 23:10 ane savare 6:40, 8:00): NSE ni roj ni file parthi. Yaadi bajar khule e pehla bane to j ganay; entry ane exit sacha open bhav par; kharch dar vakhte 0.062 %.
- Data khangi bucket `owner` ma `long_short.json`. Fakt pasand karela naam save rahe chhe, bhav ane hisab dar vakhte NSE ni file parthi fari ganay chhe. File kadhi nakho to trial fari sharu thay.
- **Trial chale tya sudhi model (`long_short_model.npz`) ane niyam badalva nahi**, nahitar parinam no arth nathi.
- **Test (NSE 2002-2026, `tools/backtest_longshort.py`)**: varshe ₹100 long + ₹100 short par kharch pachhi 2006-19 ma +35 thi +54 %, 2020-23 ma +14 %, 2024-26 ma +17 %. Slippage 0.10 % thay to 2020 pachhi no nafo lagbhag 0.

## Next Month Decay (`decay.html`: admin + jene adhikar aapo e member)
- Aavta mahina na option hedge sathe vechva kaya stock sara: expiry na 8 thi 4 trading divas pehla vechvu, expiry na 5 trading divas pachhi bandh karvu.
- **Niyam** (`collector/build_decay.py`): aavta mahina ni IV chhella 250 divas na 70 % karta unchi, IV no dharelo move 60 divas na move na 1.2x ke vadhu, e mahina ni expiry pehla result nahi (chhella 5 trading divas ma hoy to nishan sathe), ATM call ane put ma 5+ contract. Bhav shant hoy to "Ready", nahitar "Check price". Ban, kharab news, bulk deal live joyay chhe.
- **Test (NSE na sacha option bhav 2012-26, `tools/backtest_decay.py`)**: badha stock ma vechvathi kharch pachhi nafo nathi. "Ready" ma hedge sathe sarerash max loss na +6.4 % (2012-21) ane +5.6 % (2022-26), 71-73 % trade nafa ma. Expiry pachhi na 3 divas ma vechvathi nuksan.
- **Quarter na business update**: tarikh `data/business_updates.csv` (NSE filings) na chhella 6 quarter mathi, ane je tya nathi e `data/quarter_updates.csv` mathi. Bandh karvani tarikh pehla (2 divas ni salamati sathe) update aavi shake to stock yadi mathi nikli jay, pachhi hoy to nishan dekhay.
- **Aaj na bhav** (`collector/decay_live.py`): dar IV run pachhi charey strike no live bhav (vechvama kharidnar no, kharidvama vechnar no) samay sathe. IV run ne vadhu ma vadhu 25 second lage, Angel na pade to page par juno bhav rahe.
- Data khangi bucket `owner` ma `next_decay.json`. *F&O history since 2008* run pachhi roj 21:05 ane 8:25 e bane chhe. Turant: *Actions → Build Next Month Decay → Run workflow*. Adhikar: Admin page par "Next Month Decay" tick (navi column mate bhag 11 fari ek vaar Run karvo).

## Business Update Alert (`updates.html`: admin + jene adhikar aapo e member)
- Quarter na pehla divaso ma (1 thi 10 Jan, Apr, Jul, Oct) result pehla vechan, loan, utpadan na aankda aapta F&O stock, ane dar mahine auto sales. Aagli tarikh andaj chhe (chhella 6 update parthi), karan ke company pehlethi jaher karti nathi.
- **Yaadi**: `data/business_updates.csv` (2015 thi, NSE filings mathi, `collector/business_updates.py`). *Live results watch* nava update dar 10 minute e umere ane Telegram mokle. Kai rahi gayu hoy to file ma ek line umero.
- **News mathi vahelo data**: same store sales, business update ke guidance ni headline ma F&O stock nu naam hoy to *Live News* ma dekhay ane Telegram aave (stock dith divas ma ek vaar). Headline filing sathe tapaseli nathi hoti.
- **Page** (`collector/build_updates.py`): dar quarter na (auto ane bija monthly stock ma dar mahina na) 1 thi 10 divas no move, range, IV ane zigzag, shant mahina sathe sarkhamni. Roj 21:05 ane 8:25 e bane. Turant: *Actions → Build Business Update Alert → Run workflow*. Pehla andajit divas ni aagli rate admin ne Telegram.
- **Test (NSE na sacha option bhav 2018-26, `tools/backtest_updates.py`)**: update pehla ATM call + put kharidva ma fakt vechan na aankda ma sarerash nafo (+9 % premium na), pan adadha thi vadhu trade ma nuksan. Etle Strategy Calls ma `UPD` fakt trial chhe. Auto sales ma nuksan (-3 thi -4 %).

## IV vs Movement (`ivmove.html`)
- IV roj ni ketli movement dhare chhe (IV × 1.596 ÷ √252, lagbhag IV ÷ 10) ane share kharekhar ketlo halyo (True Range %, 20D / 60D, result no divas ane pachhi no divas chhodi ne) e sarkhave chhe.
- Tag: **Expensive** 1.30× ke vadhu; **Cheap** 20D par 0.90× ke ochhu ane 60D par 1.00× ke ochhu; **Sudden move** fakt 20D par ochhu; **Result near** 10 trading divas ma result; **Check first** ban, liquid strike nathi, IV 1 divas ma 50 %+ vadhi, ke taazi IV nathi.
- `collector/build_ivmove.py` darek IV run ane daily run ma `docs/data/ivmove.json` banave chhe, ane darek vakhte badha saved data par check kare chhe ke tag pachhi na 10 divas ma movement IV thi ochhi rahi ke nahi (trade ni jeet % nathi).
- Turant fari banavva: *Actions → Build IV signals → Run workflow*.

## Result IV dashboard (`results.html#riv`)
- Results page par **📊 Result IV dashboard** tab: darek script na darek result mate, result ni tarikh **jaher thai e divas thi** result pachhi na **5 trading days** sudhi roj ni IV (3:25 ni ke 9:30 ni). Result no divas (D0) ghatta rang nu khanu, pachhi na 5 divas aachha rang, jaher thayano divas dash vali border.
- "Tarikh prmane" ke "D-divas prmane" (D-15 … D0 … D+5) joi shakay. Line par click karo to darek divas ni kalake kalak ni IV (9:30 … 3:25), bhav ane chart.
- `collector/build_analytics.py` darek IV slot pachhi `docs/data/result_iv.json` banave chhe, etle IV aapo-aap bharay chhe.
- Jaher thayano divas `data/result_announced.csv` ma: NSE board meeting intimation no samay (`fetch_results.py`, juna result pan) ane live NSE / BSE check ma tarikh pehli vaar dekhai e divas (`results_live.py`). Khoto hoy to line sudhari ne `source` = `manual` lakho. Khabar na hoy to 15 trading days pehla thi IV dekhay (≈).

## Zigzag scanner (long / short gamma) (`zigzag.html`)
- `collector/build_zigzag.py` (daily run ane darek IV run pachhi) darek script na chhella 40 divas na OHLC, kalak na bhav ane IV `docs/data/zigzag.json` ma muke chhe.
- Page bhav no rasto (kalak na bhav hoy to te, nahitar Open → Low/High → Close) 1.5 % hedge step thi chalave chhe: ketli vaar delta neutral karvu padyu (Hedges) ane ketli vaar ulti disha ma (Zigzag). Step page par badlay.
- 1D / 2D / 5D / 10D / 20D, RV (High/Low thi) vs IV. **Long gamma** list: zigzag vadhu ane RV/IV 1 thi vadhu. **Short gamma** list: IV movement karta vadhu ane zigzag ochho.

- **Backtest**: Actions → *Zigzag backtest* → Run workflow. `collector/backtest_zigzag.py` 2011 thi darek 5 divase top 10 long/short picks no delta-hedged ATM straddle chalave chhe ane parinam `zigzag.html` na niche dekhay chhe (2022 pehla sachi IV nathi, etle 20D HV ne IV ganai chhe).

## Sensibull jeva tools (OI Analysis, Screener, Wizard, Calculator)
- **OI Analysis** (`oichange.html`): OI Change (strike pramane Call/Put OI ferfar, ±5/10/15 strike, Last 1/2/3 hr, 9:30 thi, Full day ke koi pan From/To), Open Interest, Multistrike OI, Option OI vs Time, Fut OI vs Time. `oi_snapshot.py` darek chain file ma chhella 5 trading divas na slot snapshot `hist` ma rakhe chhe (`OI_HIST_DAYS`). OI kalake save thay chhe etle 5/15 minute window nathi.
- **Options Screener** (`screener.html`): `docs/data/opt_screen.json` (badhi scripts na badha strikes) par IV, delta, OI change, volume ÷ OI filter.
- **Strategy Wizard** (`wizard.html`): view + target + tarikh pramane 3 limited-risk strategy. **Option Calculator** (`calc.html`): target bhav ane tarikh e option ni kimat. Banne `docs/optmath.js` (Black-Scholes) vapre chhe. Strategy builder have link ma legs le chhe: `strategy.html#NIFTY/1:CE:24000:1,-1:CE:24200:1`.

## HexaDelta jeva tools (Spike Scanner, Market Pulse)
- **Spike Scanner** (`spikes.html`): *Volume Spiker* live: Market Eye (`live_feed.py` ane Oracle par `live_stream.py`) darek stock no aaj no volume le chhe, `collector/vol_spike.py` chhella 5/15 minute no volume 20 divas ni average gati sathe sarkhave chhe -> `docs/data/live_vol.json` (dar ~2 min). *Premium Spiker*: `oi_snapshot.py` aagla kalak na snapshot thi 25 % (`SPIKE_PCT`) ke vadhu badlayela premium -> `opt_spike.json`. *Unusual Options*: volume ≥ 2× OI.
- **Market Pulse** (`pulse.html`): `live_q.json` (split-adjusted % ferfar) ane sector parthi stock ni sector sathe strength = (stock % − sector %) ÷ (IV ÷ √252).
- **OI Analysis** upar aaj nu writer summary: call wall, put wall, PCR zone, CE/PE writing.

## Login ane free/paid access (Supabase)
1. https://supabase.com par free account ane navo project banavo (Region: Mumbai).
2. Project → **SQL Editor** ma `supabase/setup.sql` paste karo, chhelli line ma `YOUR_EMAIL@gmail.com` ni jagya e tamaro email lakho, ane **Run** karo.
3. Project → **Authentication → Sign In / Providers → Email**: "Confirm email" bandh karo (free email limit ochhi chhe; access to admin j aape chhe).
4. Project → **Settings → API Keys**: 
   - *Project URL* ane *Publishable key* → `docs/config.js` ma (aa public hoy to vandho nathi).
   - *Secret key* → GitHub Secrets ma `SUPABASE_SECRET_KEY`, ane Project URL → `SUPABASE_URL`. Secret key kyarey bije na mukvi.
5. Website par tamara email thi "Navu account" banavo. Admin page: `admin.html`.

## Paper calls (fakt admin, `signals.html#paper`)
- `collector/paper_calls.py` (darek IV run ma, `build_signals.py` pachhi): "IV top 5%" signal parthi hedge sathe no paper trade (iron condor) banave chhe ane darek run ma teno P&L, target, stop loss ane chhello divas jue chhe. **Koi order mukato nathi.**
- Entry fakt 14:30 ane 15:25 na run ma. Target = premium na 50 %, stop loss = premium na 1.5 gana, 10 trading divas ke expiry no aaglo divas. Roj 5 nava, 10 chalu; 40 thi vadhu signal ek sathe aave (panic) to navo call nahi.
- Data judi private bucket `owner` ma rahe chhe, je member khudni login thi pan vanchi shakta nathi. **Ek vaar**: Supabase → SQL Editor ma `supabase/setup.sql` no bhag 8 Run karo. Actions na log public chhe, etle tema fakt ganatri lakhay chhe.
- Turant chalavva: *Actions → Paper calls → Run workflow* (IV run chalto na hoy tyare).
- Juna data no test: `python collector/store.py pull && python collector/backtest_paper.py`. Juna option na bhav nathi, etle premium IV parthi andaj chhe.

## Strategy Calls (`calls.html`: admin + jene adhikar aapo e member)
- `collector/strategy_calls.py` (darek IV run ma, `paper_calls.py` pachhi) script pramane strategy pasand kare chhe: hedged straddle, iron condor, bear call / bull put spread, straddle buy, bull call / bear put spread, synthetic + hedge. **Fakt paper, koi order nahi.** Darek call ma vadhuma vadhu nuksan nakki hoy chhe.
- **Tested** = 2022-24 ane 2025-26 banne ma nafo, NSE na sacha option bhav par (`python tools/backtest_real_prices.py`, potana computer par). 2011-21 par pan tapasyu (`... <folder> 2011 2021`): nafo hato pan ochho. **Trial** = nafo sabit nathi; fakt live record jova mate.
- **1-2 divas na straddle buy** (expiry week ma pan): expiry ni aagli sanj jo premium samanya move na 0.75x thi ochhu (Tested, expiry e 3:25 sudhi rakhvu); expiry na 2 divas pehla, tarikh ni cycle ane W.D. Gann + confirmation (Trial). Cycle / Gann ganatri: `collector/cycles.py`. Page par aagla trading divas ni cycle / Gann yaadi pan chhe. **"Potana paisa" no niyam (`worth()`)**: juna sacha bhav par kharch pachhi 2022 thi ane badha varsho ma, banne ma nafo hoy e j strategy navi call banave: FLY, CON, BECS, EXPW, EXP2, STR, GAN, UPD. Baki (CYC, LOW, BUPS, PRE, BUCS, BEPS, SYNL, SYNS) ni navi call bandh, juni call pura thai tya sudhi chale. Yaadi bharva call banti nathi: saro moko na hoy to call nahi.
- **Samay**: navi call divas ma ek vaar, 14:30 na run ma (site par aashare 14:45), jethi 15:00 thi 15:30 ma entry thai shake; e run fail thay to j 15:25 no run banave. 15:40 pachhi navi call nahi. 1-2 divas ni call chhella divase 15:25 na run ma bandh thay. `plan.html` par e j data mathi "shu karvanu" bhag (aaje bandh karvani, chalu rakhvani, navi).
- News, bulk / block deals `live_news.json` mathi; insider = NSE ni jaher PIT disclosure (`insider.py`). NSE ni aa API April-May 2026 pachhi khali aave chhe, etle nava filing fakt news parthi nishani tarike dekhay chhe.
- Data private bucket `owner` ma `strategy_calls.json`. **Member ne adhikar aapva**: ek vaar Supabase → SQL Editor ma `supabase/setup.sql` no bhag 11 Run karo (badha private page mate ek j setup), pachhi Admin page par "Strategy Calls" tick karo. Tick kadho etle tarat bandh.
- IV parthi andaj premium vado juno test: *Actions → Strategy backtest*. Turant chalavva: *Actions → Paper calls* (banne call update thay).

## Company Desk (`desk.html`: fakt admin)
- 5 desk ek page par: Risk, Market, Strategy, Position, Audit. `strategy_calls.json` ane `plan.json` mathi, badhi ganatri browser ma. AI model nathi, nakki niyam chhe. **Koi order mukato nathi.**
- Capital ane sacho P&L page par lakhvana: fakt e browser ma save thay chhe (repo public chhe, etle rakam kyay lakhvi nahi).
- Selling (hedge sathe) ane premium buying no hisab alag: selling ek trade ma capital na 0.2 %, 6 khulla; buying 0.1 %, 2 khulla. Divas -0.5 % = navo trade nahi, mahino -1 % = adadhi size, -2 % = mahina na ant sudhi bandh. Sacha paisa pehla band Tested paper call (selling 20, buying 10) sarerash nafa ma joie; etla call pachhi nuksan ma hoy e strategy ne Audit bandh kahe chhe.
- **Test (NSE na sacha option bhav, 2022-26)**: aa size sathe 5 varsh ma kul +8.7 % capital par (varshe aashare 1.7 %), sauthi moto ghatado -1.1 %. Buying +5.9 (59 expiry mathi fakt 5 ma aashare adadho nafo), selling +2.9. Kharch dar trade ma vadhuma vadhu nuksan na 2 % vadhare hoy to selling no nafo 0. Hedge sathe direction na trade (bull call, bear put spread) 0.5 % na jokhme -13.8 %. Niyam aa j varsho joi ne nakki thaya chhe, etle sachu ochhu aavi shake.
- Aaj no market data na hoy to trade nahi; option sasta hoy (`mood` = cheap) to selling call chhodi devay chhe.
- Telegram (`collector/desk.py`, IV run ma): savare, 2:45 ane bajar bandh thaya pachhi. Fakt ganatri, script na naam nahi. Fakt private chat ma jay: `TELEGRAM_CHAT_ID` group ke channel hoy to mokle nahi. Lakhan Actions log ma pan chhaptu nathi.

## Time Cycle (`timecycle.html`: admin + jene adhikar aapo e member)
- Tarikh (thi - sudhi), % (3 / 5 / 10 / koi pan) ane disha (up, down, banne) pasand karo: chhella 15 varsh ma kai script ketla varsh evi hali e yaadi. Aakha varsh ni darek tarikh nu table pan chhe. Badhi ganatri browser ma thay chhe.
- Shani / ravi ke raja hoy to pachhi no trading divas ganay chhe. "Usual" = e script varsh na koi pan samaye aavo move ketli vaar kare chhe; "luck" = fakt nasib thi ketli script pass thay.
- `collector/build_timecycle.py` khangi bucket `owner` ma `time_cycle.json` ane `time_cycle.bin` (lagbhag 3 MB) muke chhe, athvadiye ek vaar (daily run ma) ke script ni yaadi badlay tyare. Turant: *Actions → Build Time Cycle → Run workflow*.
- `data/price_breaks.csv`: split, bonus, demerger, rights ni ex-date, jethi e divas no khoto ghatado na ganay. Navi tarikh daily run NSE mathi umere chhe.
- **Member ne adhikar aapva**: ek vaar Supabase → SQL Editor ma `supabase/setup.sql` no bhag 11 Run karo (badha private page mate ek j setup), pachhi Admin page par "Time Cycle" tick karo.

## W.D. Gann Levels (`gann.html`: admin + jene adhikar aapo e member)
- Darek script na aagla trading divas na level: Square of 9, top-bottom range na bhag, Gann angle (1x1, 1x2, 2x1), juna top / bottom. Aagla 60 divas ni Gann tarikh pan. Niyam: `collector/build_gann.py`.
- **Test (2011-2026, `tools/backtest_gann.py`)**: bhav aa level par random level jetli j vaar atkyo (2025-26: 50.6% same 50.4%). Etle level fakt jova mate chhe, buy / sell signal nathi.
- Data khangi bucket `owner` ma `gann.json`. Adhikar: Admin page par "W.D. Gann Levels" tick. Roj daily run ma bane chhe. Turant: *Actions → Build Time Cycle → Run workflow*.

## F&O Cycle ane Gann dates (`ganndates.html`: admin + "W.D. Gann Levels" tick)
- MCX page jevu j, badhi F&O script mate: aagla 60 divas ni Gann tarikh, ane aagla 45 divas na e athvadiya je 15 mathi 70 %+ varsh ek j disha ma gaya. Athvadiya nu table "Time Cycle" tick hoy to j dekhay.
- Navi file nathi: tarikh `gann.json` mathi, athvadiya `time_cycle.json` na `w` mathi (roj daily run ma nava). Etle Supabase ma kai navu run karvanu nathi. Turant: *Actions → Build Time Cycle → Run workflow*.
- **Test (`tools/backtest_gann_dates.py`, NSE 2008-2026, 383 stock, 1,09,108 Gann tarikh)**: Gann tarikhe top / bottom 36.3 %, koi pan divase 36.0 %. Ek j disha na athvadiya: 80 %+ vala 3,414 case ma pachhina varshe 54.3 %, koi pan athvadiye 50.8 %. Etle signal nathi.
- **IV Cycle** (page par upar biju button, `ganndates.html#iv`): kai tarikhe kai script ni IV chhella 15 mathi 70 / 80 / 90 %+ varsh ma ghati ke vadhi. Aagla 15 / 45 / 90 divas na athvadiya ke potani tarikh. Line par click = darek varsh. Banne divase ek j expiry mahina ni IV sarkhavay chhe. Expiry na 3 ke ochha trading divas baki hoy tyare chalu mahina ni, fakt call ke put parthi ganeli, ane ek divas na kudka vali IV ganati nathi.
  - Data `iv_cycle.bin` (`collector/build_ivcycle.py`), *F&O history since 2008* na run ma mahina ma ek vaar bane chhe. Adhikar: page jevo j, "W.D. Gann Levels" tick (bhag 11 fari ek vaar Run karvo; tya sudhi fakt admin ne dekhay). Turant: *Actions → F&O history since 2008 → Run workflow* (full tick).
  - **B.E.P. IV** column: result ni tarikh jaher thai te divas nu ATM premium result sudhi etlu j rahe te mate joiti IV = te divas ni IV x root(tyare expiry na divas / result e expiry na divas). `bep_rows()` (`collector/build_analytics.py`) darek IV run ma `bep.json` banave chhe; Results page (Upcoming ane Result IV) ma pan dekhay chhe. Test (2022-26, 3,154 result): 84 % ma result pehla IV vadhi, B.E.P. sudhi 18 % ma pahonchi.
  - **Test (`tools/backtest_ivcycle.py`, 2017-2026)**: 80 %+ vala athvadiya ma IV pachhina varshe 60.2 % vaar fari ghati (koi pan athvadiye 52.9 %), 59.5 % vaar fari vadhi (46.9 %). Etle thodi madad, pakko signal nahi.

## MCX Cycle ane Gann dates (`mcx.html`, `timecycle.html?mcx`: fakt admin)
- NATURALGAS, CRUDEOIL, GOLD, SILVER, COPPER: aagla 60 divas ni Gann tarikh ane aagla 45 divas na e athvadiya je 15 mathi 70 %+ varsh ek j disha ma gaya. "Time Cycle: any date" button thi koi pan tarikh.
- **Koi bhav kyay nathi**: file ma fakt tarikh ane % move, Actions na log ma pan nahi. File `page_of_file` ma nathi, etle Supabase fakt admin ne vanchva de chhe.
- Top / bottom US future parthi (2000 thi, Yahoo), karan ke MCX teni pachhal chale chhe. Gann tarikh MCX na bhav parthi pan (Angel One, 5 varsh), page par button chhe. 2021-26 ma MCX na mota top / bottom (20 divas) mathi crude ma 78 %, natural gas ma 69 %, sona ma 61 %, chandi ma 52 % US thi 1 divas ni andar hata.
- Natural gas ane crude no navo mahino sharu thay te divas no bhav no kudko `rolls()` kadhi nakhe chhe.
- **Test (US future, `tools/backtest_mcx.py`)**: Gann tarikhe top / bottom 34.7 %, koi pan divase 35.0 %. Ek j disha na athvadiya: pachhina varshe 49.7 %, koi pan athvadiye 51.6 %. Etle signal nathi.
- **IV Cycle** (page par upar button, `mcx.html#iv`): kaya mahina ma ane kai tarikhe IV chhella 15 varsh ma ketli vadhi ke ghati. Khana par click = darek varsh. Data `mcx_iv.json` (`collector/build_mcx_iv.py`), fakt admin.
  - MCX option ni juni IV malti nathi, etle US no 30 divas no IV index: crude OVX, sonu GVZ, chandi VXSLV (FRED + Yahoo). Natural gas ane copper no koi free IV itihas nathi: tya US future nu 20 divas nu sachu movement chhe, IV nahi (page par lakhelu chhe).
  - Button "MCX ni potani IV": KASHYAP ni MCX AIO Excel (2022 thi) + live, `mcx_live_hist.json` mathi page pote vanche chhe. 2 varsh thi ocho data hoy to button chhupayelu rahe. US index sathe sarkhamni (30 divas, ek j disha): crude 85 %, chandi 82 %, sonu 74 %; movement: gas 66 %, copper 61 %.
  - MCX na potana option ni ATM IV (Angel One) have thi darek session pachhi save thay chhe (`own`). Aa fari banavi shakay nahi, etle file na vanchay to run atki jay chhe.
  - **Test (`tools/backtest_mcx_iv.py`)**: 70 %+ varsh ma vadheli IV na athvadiya pachhina varshe 53.6 % vaar fari vadhya (koi pan 44.5 %), ghatela 57.7 % (52.7 %). Etle thodi madad, signal nahi.
- `collector/build_mcx.py`, workflow *Build MCX dates* (Mangal thi Shani savare 5:53 ane 7:53). Turant: *Actions → Build MCX dates → Run workflow*.

## MCX Live IV (`mcxiv.html`: fakt admin)
- MCX na badha option (crude, natural gas, sonu, chandi, copper, zinc ane mini, je Angel One ni list ma hoy) ni ATM IV, savare 9:00 thi 23:30 / 23:55 sudhi dar minute. Page 20 second e navo data jue chhe.
- IV = ATM call ane put ni sarerash, Black-76 thi MCX future par (`build_mcx_iv.py` na `contracts`, `implied`). Bhav = buyer-seller no vachlo bhav, gap 10 % thi vadhu hoy to chhelli 10 minute no trade. Bhav na male to IV save thati nathi; page par chhelli sachi IV ane teno samay dekhay.
- Expiry na 4 divas pehla thi aagli expiry mukhya bane chhe. "Aaglo divas" hammesha e j expiry ni IV chhe.
- Dar kalake (9:30 ... 22:30, 23:25) history `mcx_live_hist.json` ma save thay chhe; aa fari banavi shakay nahi. Min / Avg / Max, IVP, IV Rank 20 divas pachhi chalu thay.
- **Strike-wise table** (`mcxiv.html#strike`): KASHYAP ni MCX AIO Excel jevu, darek strike ni call ane put IV, ek reading = ek column, navi reading dabi baju. Data `mcx_smile_<NAME>.json`.
- **Juni Excel**: `tools/import_mcx_excel.py` password vagar ni Excel mathi `mcx_excel.json` banave chhe (2022 thi). Page par "Juni IV nakho" button thi private `uploads/` ma jay, pachhi *MCX live IV* run ene umere ne file kadhi nakhe. Juni reading par kadi lakhatu nathi. **Excel ke `mcx_excel.json` repo ma kyarey na nakhvi.**
- `collector/live_mcx.py`, workflow *MCX live IV* (ek run puro thay etle biju sharu kare). Turant: *Actions → MCX live IV → Run workflow*. Log ma koi bhav ke IV lakhati nathi.

## Private page na adhikar (darek page no alag tick)
- Strategy Calls, Time Cycle, W.D. Gann, Breakout Trap Check, Aajno Plan, F&O History, Long-Short Trial, Next Month Decay: Admin page par darek no potano tick. Badha tick sharu ma bandh hoy chhe, etle tick na aapo tya sudhi fakt admin joi shake. History ni Excel (`history/xl/`) mate Download tick pan joie. Ek tick thi biju page ke teno data khulto nathi (Supabase na niyam thi lock).
- **Ek vaar setup**: Admin page par "Copy the text" → Supabase SQL Editor ma paste → Run (`docs/setup-pages.sql`, e j `supabase/setup.sql` no bhag 11; Ask AI nu SQL pan aama j chhe). Fari chalavo to pan vandho nathi, aapela tick rahe chhe.
- **Ghana member ne ek sathe**: Admin page → "Give access to many members together": member tick karo ke email paste karo, tool tick karo, "Give access" ke "Remove access". Fakt tick karela tool badlay chhe; list ma na hoy e email nava member tarike umeray. Navu setup nathi joitu.
- Navu private page: `setup.sql` bhag 11 ma column, `my_pages()` ma naam, `page_of_file()` ma file; `docs/common.js` ma `PAGE_LINK`, `docs/admin.html` ma `PAGES`. Bhag 11 ane `setup-pages.sql` sarkha rakhva.

## F&O History 2008 thi (`history.html`: admin + jene adhikar aapo e member)
- Januari 2008 thi F&O ma aaveli **darek** script (nikli gayeli pan): roj ni IV, movement % ane jodi, varsh pramane sarerash, F&O ma kyarthi kya sudhi, juna naam. Script par click = chart ane roj nu table. Download tick hoy to Excel (IV, Movement, Jodi) pan.
- Source: NSE ni roj ni F&O ane share files (`collector/history_days.py`, `collector/build_history.py`). IV = bandh bhav na ATM call + put ane e j mahina na future parthi; live IV thi thodo farak hoy. Expiry pehla na 5 trading divas ma aavta mahina ni. ≈ = fakt call ke put ma sodo thayo, bijo future parthi ganyo. Khali = najik na option ma sodo j nathi (2008-2012 ma vadhare).
- Workflow *F&O history since 2008*: roj 21:05 ane bija divase 8:25. Pehla run ma badhu download thay (lagbhag 40 minute). Hathe: *Actions → F&O history since 2008 → Run workflow*.
- Data khangi bucket `owner` ma: `history/` (page), `history_raw/` (fakt admin). Split, bonus ane demerger na divas no khoto move kadhyo chhe (`data/price_breaks.csv` + `OLD_BREAKS`).

## AI assistant (`ask.html`, "Ask AI")
- Member Gujarati, Hindi ke English ma sawal puchhe; Claude AI website na saved data mathi shodhi ne jawab aape. Data na hoy to "nathi" kahe. Kharid-vechan ni salah aapto nathi.
- **Free bhag (AI vagar, setup vagar)**: "aa tool su batave chhe", "IVP etle su" jeva sawal no jawab `docs/asktool.js` browser ma j aape chhe (Gujarati, Roman Gujarati, Hindi, English). Page ni vigat `docs/guide.js` mathi aave chhe, je Learn page pan vapre chhe. Navu page banavo to `guide.js` ma entry umero; biji bolchal na naam ane tunko jawab `asktool.js` na `P` ma, shabd `W` ma. Menu ma chhupayelu private page (jem ke Strategy Calls) samjavatu nathi.
- Server code: `supabase/functions/ask/index.ts` (Supabase Edge Function, naam `ask`). AI key fakt tya secret `ANTHROPIC_API_KEY` ma rahe chhe, website ke GitHub ma nahi.
- Data member na potana login thi, fakt `data` bucket ni nakki files mathi vanchay chhe. **Strategy Calls ane Paper calls (`owner` bucket) aa code kholto j nathi**, etle AI e koi ne kahi shakto nathi.
- **Setup ek vaar**: Admin page → "AI assistant" → 4 step (SQL = `docs/setup-pages.sql`, bhag 11, Claude API key, secret, function). Pachhi "On for members" tick karo. Tick vagar badhu bandh rahe chhe.
- **Kharcho**: darek sawal no kharcho `ai_usage` table ma lakhay chhe (sawal pote save thato nathi). Admin page par model, member dith roj na sawal ane mahina ni limit ($) badlay. Limit puri thay to jawab bandh. Claude Console ma auto-reload bandh rakho, to credit thi vadhare kyarey na kapay.
- Function no code badlay to Supabase → Edge Functions → `ask` → Code ma navo code paste kari Deploy karvo pade (aapo-aap nathi thatu).

## Download no adhikar (CSV / Excel)
- Download fakt admin ane Admin page par "ડાઉનલોડ છૂટ" tick karela members j kari shake. Biji badha members website par data joi shake, pan download na kari shake.
- "ફક્ત IV ડેશબોર્ડ ડાઉનલોડ" tick (`can_iv_dl`): member ne fakt IV dashboard nu Excel (CSV) button male, biji koi file nahi (script ni history pan nahi). Setup: Admin page par "Copy the text" (`docs/setup-pages.sql`).
- Pehli vaar Supabase → SQL Editor ma `supabase/setup.sql` no bhag 5 Run karo. Aa Excel files (`sheets/`) ne storage ma pan lock kare chhe, etle fakt button chhupavvanu nathi.

## Trap ane News Alerts (`alerts.html`)
- **Trap alerts** (`collector/build_traps.py`, darek IV run pachhi ane sanje daily run pachhi): bull/bear trap (20 divas na high/low thi fail breakout), gap trap, stop-loss hunt (lambi wick), volume pan move nahi, panic day, squeeze, intraday trap (kalak na bhav), IV vadhi pan bhav sthir (news ni dharana), result najik, VIX jump, expiry. Niyam `collector/alerts_lib.py` ma lakhela chhe.
- **News + duniya na market** (`collector/fetch_news.py`, workflow *News, global markets and alerts*): market time ma dar 15 minute, baki kalake. Yahoo Finance (Nifty, Bank Nifty, Fin Nifty, Midcap, Sensex, VIX, US, Asia, crude, rupee), market news RSS feeds, NSE F&O ban list. Risk score 0-100 badha page par upar dekhay chhe jyare "Savdhan" ke vadhare hoy.
- **Event calendar**: `data/events.csv` ma navi date (Fed, RBI, Budget...) umero. Expiry dates aapo-aap umeray chhe.
- Company na biji naam thi news match karva: `data/news_aliases.csv`.
- Aa alerts chetavni chhe, kharid-vechan ni salah nathi. Paisa lai ne signal/salah aapvi hoy to SEBI registration (RA/IA) jaruri chhe.

## Live News ane Market Eye (`live.html`)
- `collector/live_feed.py`, workflow *Live news and Market Eye*: market na divase 9:00 thi 3:40 (be run: 9:00-12:20 ane 12:20-3:40, karan ke GitHub ek job 6 kalak thi vadhu nathi chalavtu).
- **Market Eye**: dar 20 second e badha F&O stock na bhav (Angel One; na male to NSE). Navo Day High / Low, Week (chhella 5 divas), Month (21 divas), 52 Week High / Low, Open = High / Low, R1-R3 / S1-S3 pivot todyo te samay sathe `live_eye.json` ma.
- **Company News**: dar minute NSE + BSE ni badhi corporate announcements (results, order, M&A, dividend, management, SEBI...) ane NSE bulk / block deals, `live_news.json` ma (3 divas). Market pachhi *News* run dar kalake update kare chhe.
- Darek page par niche dabi baju **LIVE** button: Market Eye ane News nani window ma khule, khasedi ane moti-nani kari shakay.
- **Supabase free limit (5 GB download / mahino)**: website aakhi file ek j vaar le chhe (browser ma rakhe chhe), pachhi fakt nani update file: chhella 90 second na event dar 30 second e, chhella 5 minute ni news dar 90 second e, bhav dar 3 minute e. Window bandh hoy ke tab chhupayeli hoy to kai download nathi thatu. Andaj: ek member aakho divas window khuli rakhe to ~3-4 MB/divas, etle 30 member = ~2-2.5 GB/mahino. Supabase → Usage ma Egress jota rehjo.
- **F&O ban list live**: Market Eye no run dar 3 minute e NSE ni ban list ane live ban % lai ne `docs/data/ban_live.json` banave chhe. Alerts page khulu hoy to ban tab dar ~1 minute e aa nani file (~2 KB) jue chhe. News run (`news.json`) backup chhe.
- **Ban mathi bahar pop-up**: je stock aagla trading divas ni ban list ma hato ane aaj ni ma nathi (`news.json` → `ban.out`), teno pop-up darek page par savare 2 vaar aave chhe: 9:00-9:07 ane 9:08-9:15. Website khuli hovi joie.
- **GitHub Actions**: repo public hoy tya sudhi minutes free. Private karya pachhi free 2,000 minute mahine puri na thay, etle badha job potana Oracle server par chale chhe (variable `RUNNER` = `gskk`, `server/README.md` no bhag 5). Variable kadhi nakho to job pachha GitHub na computer par chale.

## Health check: takleef aave te pehla alert (`collector/health.py`)
Workflow *Health check (early alerts)*: dar working day **savare 08:00** (pehla IV slot 9:30 pehla) ane roj **sanje 18:30**.
- **Angel One**: API key, client code, PIN, TOTP thi login karine NIFTY no bhav le chhe. Login na thay to 9:30 pehla Telegram par 🔴 alert, sathe shu badalvu (kayo secret) e lakhelu.
- **NSE / BSE**: ban list, F&O lot file, event calendar ane BSE results API haju juna format ma jawab aape chhe ke nahi.
- **Data taazo chhe?** IV (chhella trading day na 8 slot), daily bhav, news (3 kalak), Market Eye, ban list. NSE ni holiday list thi raja na divas chhodi de chhe. NSE list na aape to `collector/nse_holidays.py` ni yaadi vapray; dar varshe December na ant ma navu varsh tya ane `docs/common.js` na `HOLIDAYS` ma umerva.
- **Supabase**: chalu chhe (pause nathi), storage 1 GB mathi ketlu vaparyu (70% = 🟡, 90% = 🔴), ane chalu member pramane download no andaj (5 GB / mahino). Health check roj Supabase vapre chhe etle 7 divas vagar use thi pause nahi thay. Saacho egress aankdo fakt Supabase → Usage ma dekhay chhe.
- **GitHub**: koi workflow bandh to nathi, IV / daily / news / keep-alive samay sar safal chalya ke nahi.
- **Navi expiry / navi F&O script**: badhi script ma aavta mahina ni expiry chhe ke nahi, ane F&O list ma navi script aavi ke nikli gai (navi script no sector `data/sectors.csv` ma na hoy to e pan kahe).
- **Telegram**: savare roj ek message aave (✅ badhu barabar, ke 🔴/🟡 problem nu list). **Savare message na aave to j samajvu ke GitHub ma j takleef chhe.** Sanje fakt navo problem hoy to j message.
- **Admin page** par upar *System health* box ma pan aa j list dekhay. Chhello check 30 kalak thi juno hoy to tya laal chetavni.
- **Dar minute nu save alert (Supabase watchdog)**: GitHub modu chale ke bandh hoy to pan alert time par aave, etle aa check Supabase ni andar j dar minute chale chhe (`supabase/setup.sql` bhag 12, pg_cron). Slot pachhi 12 minute ma IV save na thai hoy to Telegram par ⏰ message (moda save thay to ✅), Market Eye 10 minute thi atke, daily bhav 17:15 sudhi na aave, savar no Health check 09:15 sudhi na chale, news 90 minute thi juni hoy. Darek vaat divas ma ek j vaar. Setup: Supabase → SQL Editor ma bhag 12 Run karo, pachhi tena ant ni 2 Telegram line (token ane chat id GitHub secret jevi j) ane test line. Health check roj NSE ni raja ni list Supabase ma muke chhe ane jove chhe ke watchdog chale chhe.
- Hathe chalavvu: *Actions → Health check (early alerts) → Run workflow* (dry_run = fakt log ma juo, kai mokle nahi).

## Sector Movement (`sector.html`)
- Darek sector (BANK, IT, PHARMA... ane ALL = badha F&O sher, INDX = index) ni roj ni **average True Range %** (max(H−L, H−prev C, prev C−L)/C, gap sathe), average Chg %, |Chg| %, ketla vadhya / ghatya, 5D / 20D / 6M average.
- Tarikh pasand karo to e divas nu sector table; sector par click karo to chart, e divas na sher ane roj no itihas.
- Tarikh prmane grid: darek divas x darek sector (6 mahina ni average karta vadhu = naarangi).
- Download: divas nu CSV, grid CSV, sector nu CSV, ane aakho itihas CSV (Excel ma khule). Repo ma `data/sector_moves.csv` pan roj save thay chhe.
- `collector/build_analytics.py` daily run ma banave chhe. Juna divaso mate pan aaj nu sector list vaprai chhe.

## Excel Sheets (`sheets.html`)
- `collector/build_sheets.py` badho saved data laine 2 Excel banave chhe. Website na **Excel Sheets** page parthi download thay chhe (login sathe, data private j rahe chhe).
- **IV_History.xlsx**: darek script, darek divas ni ek line: savar, 12 PM ane closing ATM IV ane Change (closing − savar). 21-12-2026 pehla no data tamara Excel mathi (savar = 10:00, closing = 3:30 ni closing ATM IV); 21-12-2026 thi live collector: 9:30, 12:00, 3:25. "Times" column darek line no samay batave chhe. Darek IV run pachhi aapo-aap fari bane chhe.
- 12 PM mate collector have **12:00** vagye pan IV le chhe. Live divase 12:00 ni IV na hoy to 12:30 ni vapray chhe.
- **Movement_<VARSH>.xlsx**: darek script na tarikh-var Open, High, Low, Close, Prev Close, Chg %, Range %, Volume, 2011 thi. Darek varsh ni judi file (badha varsh ek sathe Excel ni 10 lakh line ni limit vatavi de). Chalu varsh ni file sanje 4 vagya na daily run pachhi update thay chhe; juna varsh ni file data badlay to j fari bane chhe.
- Sauthi navo divas upar; Excel ma pehli line na filter thi script ke tarikh pasand karo.

## VOL, JODI ane Movement sheet (Excel jevi, `vol-sheet.html`, `jodi-sheet.html`, `move-sheet.html`)
- Script line ma, tarikh column ma (navi tarikh jamni baju), varsh pasand karo. Pili column = Last ane average. "⬇ Aakhi Excel" thi badha varsh ni Excel (tamari Excel jevu j layout).
- **VOL** = closing ATM IV, **JODI** = current month ATM straddle (CE + PE) bhav na % ma, **Movement** = roj ni movement % (true range), 2019 thi.
- Juno data tamari AIO Excel (VOLL, JODI, Sheet2) mathi, 06-11-2026 sudhi. Navo data: VOL = closing IV (live 3:25), JODI = live 3:25 straddle / bhav, Movement = daily candle mathi max(H−L, H−prev C, prev C−L) / C × 100.
- VOL sheet page par **Avg / Min / Max na divas** jate pasand thay (5 thi 252, ke potano aankdo): `GRID.days`, `docs/grid.js`. Excel file ma 60 divas j rahe chhe.
- `collector/build_grids.py` darek IV run ane daily run ma banave chhe.
- **Juni Excel upload**: pehli vaar Supabase → SQL Editor ma `supabase/setup.sql` no bhag 4 Run karo. Pachhi Admin page → "Juni Excel upload". Aagla daily run ma `tools/import_old_aio.py` import kari ne upload kareli file kadhi nakhe chhe.

## Result dates NSE + BSE ane Live result alert
- **Daily run**: NSE (`collector/fetch_results.py`) ane BSE (`collector/fetch_results_bse.py`) banne mathi result dates. Amuk company date fakt BSE par j aape chhe, e pan have list ma aave chhe.
- **Results page → Check column**: tarikh kya confirm chhe: `✓ NSE + BSE`, `✓ NSE`, `✓ Fakt BSE par`, `⚠ NSE ane BSE ni tarikh judi`, ke `Expected` (haju banne ma nathi: NSE / BSE link thi hathe check karo).
- **Live watch** (`collector/results_live.py`, workflow *Live results watch (NSE + BSE)*): result season (Jan, Feb, Apr, May, Jul, Aug, Oct, Nov) ma dar 10 minute 9:00 thi 22:30 IST, baki na mahina ma dar 2 kalake. Navu result ke navi result date aave etle **darek page par pop-up** ane Results page na **🔔 Live** tab ma highlight. Koi pan vakhte *Actions → Live results watch → Run workflow* thi turant chalavi shakay.
- Navu result pakdai jay etle e `data/results_live.csv` ma save thay chhe, ane e j run ma Results, Scanner, Alerts, IV table (DOR) ane Zigzag page fari bane chhe. Biji site update mate sanje na daily run ni raah nathi jovi padti.
- IV table ma result date (DOR) have NSE, BSE ane live watch mathi aave chhe. `data/results.csv` ma tame lakheli date hoy to e j vapray chhe.
- GitHub scheduled run kyarek 5-15 minute, ane kyarek 1 kalak thi vadhu modu chalave chhe (28 ane 29-12-2026 e 9:30 ni IV aa karane chuki gai). Etle *Morning start (9:30 IV)* workflow (`collector/morning_start.py`) savare 5 vagya pachhi chalu thai ne 8:35 e IV run ane 8:55 e Market Eye pote chalu kare chhe.

## Gap scanner (market pachhi aavela result) — Results page → *Gap scanner* tab
- Je result market bandh hoy tyare aavya (3:30 PM pachhi, 9:15 AM pehla ke raja na divase), emno bija divas no **gap up / gap down %**, result pehla na chhella close thi.
- Script pramane: sarerash gap, ketli vaar gap up / down, sauthi moto gap, IV e ek divas mate ketlu ganyu hatu ena karta gap ketli vaar moto, ane 9:30 ni IV (IV crush). Script par click = darek result ni list (High, Low, Close, Open→Close, pehla 5 divas, D+3).
- Result no **samay** NSE / BSE par result na pehla filing parthi: `data/result_times.csv` (`collector/fetch_result_times.py`). Pehla daily run ma juna results na samay ek vaar bharay chhe (lagbhag 20 minute); fari bharva hoy to *Actions → Daily prices, results, analytics → Run workflow* ma **times_backfill** tick karo. Navo samay daily run (BSE) ane live watch (`data/results_live.csv`) ma aave chhe.
- Samay na male e results "Time not known" chhe: filter ma "+ time not known" pasand karo to e market pachhi ganay.

### Telegram alert (optional)
1. Telegram ma **@BotFather** kholo → `/newbot` → naam ane username aapo. Te ek **token** aapse (`123456:ABC...`). Aa token kyarey chat, email ke code ma na lakhvo.
2. Tamaro bot kholi ne **Start** dabavo (group/channel ma joie to bot ne tya add karo, channel ma admin banavo).
3. Chat ID: browser ma `https://api.telegram.org/bot<TOKEN>/getUpdates` kholo ane `"chat":{"id": ...}` no number lo (channel mate `@channel_username` pan chale).
4. GitHub repo → **Settings → Secrets and variables → Actions → New repository secret**:
   - `TELEGRAM_BOT_TOKEN` = token
   - `TELEGRAM_CHAT_ID` = chat id
5. *Actions → Live results watch → Run workflow* ma **test_telegram** tick kari ne chalavo: Telegram ma test message aavvo joie. Pehla run ma message nathi jato (juna results no dher na aave), pachhi darek navu result / navi date Telegram ma aavse.

## Split ane bonus
- Split / bonus na divase juna bhav (`docs/data/px`) aapo-aap nava share pramane thay chhe (`fetch_prices.py` → `merge`, `build_analytics.py` → `split_factor`), etle 50 % ke 95 % no khoto ghatado koi page par nathi aavto. Daily candle aave te pehla (divas darmiyan) Trap, IV Signals ane dashboard pan aa j factor vapre chhe.
