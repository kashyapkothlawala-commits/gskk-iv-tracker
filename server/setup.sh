#!/bin/bash
# Sets up the Market Eye live server on a fresh Ubuntu VM (Oracle Cloud Always Free). Safe to run again.
# Run by .github/workflows/live-server.yml:  sudo bash /tmp/setup.sh <branch>   (settings in /tmp/gskk-live.env)
set -euo pipefail
BRANCH="${1:-main}"
REPO=https://github.com/kashyapkothlawala-commits/gskk-iv-tracker
APP=/opt/gskk
export DEBIAN_FRONTEND=noninteractive

echo "== swap (the 1 GB VM needs it while the Angel scrip list loads)"
if ! swapon --show | grep -q .; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

echo "== packages"
apt-get update -q >/dev/null
apt-get install -y -q git python3-venv python3-pip curl >/dev/null
if ! command -v cloudflared >/dev/null; then
  ARCH=$(dpkg --print-architecture)
  curl -fsSL -o /tmp/cloudflared.deb "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-${ARCH}.deb"
  dpkg -i /tmp/cloudflared.deb >/dev/null
fi

echo "== user and code ($BRANCH)"
id gskk >/dev/null 2>&1 || useradd --system --create-home --shell /usr/sbin/nologin gskk
if [ ! -d "$APP/.git" ]; then
  rm -rf "$APP"
  git clone -q --depth 1 --filter=blob:none --no-checkout -b "$BRANCH" "$REPO" "$APP"
  git -C "$APP" sparse-checkout set --no-cone '/collector/' '/data/' '/server/' '/docs/config.js'
  git -C "$APP" checkout -q "$BRANCH"
else
  git -C "$APP" fetch -q --depth 1 origin "$BRANCH"
  git -C "$APP" checkout -q -B "$BRANCH" FETCH_HEAD
fi
mkdir -p "$APP/docs/data"
python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q --upgrade pip
"$APP/.venv/bin/pip" install -q -r "$APP/collector/requirements.txt" -r "$APP/server/requirements.txt"
chown -R gskk:gskk "$APP"
git config --system --add safe.directory "$APP" 2>/dev/null || true

echo "== settings"
if [ -f /tmp/gskk-live.env ]; then
  install -m 640 -o root -g gskk /tmp/gskk-live.env /etc/gskk-live.env
  rm -f /tmp/gskk-live.env
fi

echo "== services"
cp "$APP/server/gskk-live.service" "$APP/server/gskk-tunnel.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable -q gskk-tunnel gskk-live
systemctl restart gskk-tunnel gskk-live
sleep 15
systemctl --no-pager --lines=0 status gskk-tunnel gskk-live | grep -E 'Active|●' || true
echo "== health"
curl -fsS http://127.0.0.1:8080/health && echo
for i in 1 2 3 4 5 6; do
  H=$(curl -fsS http://127.0.0.1:20241/quicktunnel 2>/dev/null | python3 -c 'import json,sys;print(json.load(sys.stdin).get("hostname",""))' || true)
  [ -n "$H" ] && break; sleep 5
done
echo "TUNNEL=https://$H"
journalctl -u gskk-live --no-pager -n 15 || true
