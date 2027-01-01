# Market Eye live server (free, Oracle Cloud Always Free)

Market Eye normally checks prices every 20 seconds from GitHub Actions. With this small always-on server it
updates **every second**: the server listens to Angel One's price WebSocket (every tick of every F&O stock), runs
the same Market Eye rules (`collector/live_feed.py`), and sends new events and prices straight to every open website.

```
Angel One ticks ──► VM: collector/live_stream.py ──► wss://<random>.trycloudflare.com/ws ──► website (live.js)
                         │                              (Cloudflare quick tunnel: free https, no open ports)
                         └─► Supabase files every 20 s / 2 min (same as before) ──► fallback for the website
```

- Nothing changes when the server is off: the GitHub run (`live.yml`) sees that `live_eye_d.json` has no fresh
  `ws` address and fetches the prices itself every 20 s, and the website reads the files every 30 s.
- While the server is on, the GitHub run only does the news, so Angel is not asked twice.
- Only members whose plan is active can connect (the server checks `has_access()` in Supabase with the member's login).
- The VM updates its own code every weekday at 08:50 IST from a git copy on its disk (`server-code.yml` keeps it new), logs in to Angel at 09:05 and stops at 15:36.
- Cost: Oracle Always Free (VM, 10 TB a month outbound) + Cloudflare quick tunnel: ₹0.

## Setup steps (Gujarati)

### 1. Oracle account (ek j var)
1. <https://www.oracle.com/cloud/free/> kholo, **Start for free** dabavo.
2. Email, naam, desh **India** naakho. **Home Region** ma **India West (Mumbai)** ke **India South (Hyderabad)** pasand karo (pachhi badlay nahi).
3. Card ni vigat tame j Oracle ni site par naakho. Oracle nani rakam hold kari ne pachhi chhodi de chhe.
   Card ma international / online payment ON hovu joie.
4. Account taiyar thay pachhi **"Upgrade to Pay As You Go" na dabavta.** Free Tier ma koi bill nathi aavtu.

### 2. Server (VM) banavo
1. Oracle console ma **☰ Menu → Compute → Instances → Create instance**.
2. Name: `gskk-live`.
3. **Image**: *Change image* → **Canonical Ubuntu 24.04**.
4. **Shape**: *Change shape* → **Ampere → VM.Standard.A1.Flex, 2 OCPU, 12 GB**.
   "Out of capacity" aave to thodi vaar pachhi ke bija divase fari try karo. Nanu **E2.1.Micro** na leta: badha job mate te nanu pade.
   Shape par "Always Free-eligible" lakhelu hovu joie.
5. **Networking**: je chhe te j rakho (new VCN, public IPv4 address = Yes).
6. **Add SSH keys**: **Generate a key pair for me** → **Download private key** dabavo. Aa `.key` file saachvi ne rakho.
7. **Create** dabavo. 1-2 minute ma "Running" thashe. Tya **Public IP address** (jem ke `140.245.x.x`) copy karo.

Koi port kholvano nathi.

### 3. GitHub ma 2 secret umero
Repo → **Settings → Secrets and variables → Actions → New repository secret**:
- `VM_HOST` = Public IP (jem ke `140.245.12.34`)
- `VM_SSH_KEY` = download kareli `.key` file Notepad ma kholi ne **badhu lakhan** (`-----BEGIN` thi `-----END ...-----` sudhi)

Angel ane Supabase na secret pehla thi j chhe, e server par aapo aap jashe.

### 4. Setup chalavo
Repo → **Actions → "Live server setup (Oracle)" → Run workflow**. 3-5 minute ma lilu ✓ thashe.
Pachhi kai karvanu nathi. Bije divase 09:15 thi Market Eye niche "live, every second" batavshe.

### 5. Repository private karo ane badha job server par lavo
Aa kram j rakho. Bhag 4 ma health check lilu aave (Angel, NSE, BSE, Supabase badhu server par thi chale) pachhi j aagal vadho.
1. Repo → **Settings → General** → sauthi niche **Danger Zone → Change visibility → Make private**.
2. Repo → **Settings → Actions → Runners → New self-hosted runner**. "Configure" ma `--token` pachhi no code copy karo (1 kalak chale).
3. **Actions → "Live server setup (Oracle)" → Run workflow**, `runner_token` ma e code nakho.
4. Runners page par `gskk-1` thi `gskk-6` **Idle** dekhay pachhi: **Settings → Secrets and variables → Actions → Variables → New variable**: `RUNNER` = `gskk`.

Repo fari public karvo hoy to pehla `RUNNER` variable ane badha runner kadhi nakho: public repo ma bahar na loko server par program chalavi shake.
Server bandh hoy tyare `RUNNER` variable kadhi nakho, etle job GitHub na computer par chale (free 2,000 minute mathi).

## Notes
- Oracle can stop an Always Free VM that stays almost idle for 7 days (CPU under 20%). If the VM shows "Stopped" in the
  console, press **Start**; the service starts by itself and the website falls back to the 20 s files meanwhile.
- The tunnel address changes when the tunnel restarts; the server publishes the new one in `live_eye_d.json` within a minute.
- Logs: `ssh -i <key> ubuntu@<ip>` then `journalctl -u gskk-live -f`. Health: `curl 127.0.0.1:8080/health`.
- Run the setup workflow again after changing any Angel / Supabase secret.
