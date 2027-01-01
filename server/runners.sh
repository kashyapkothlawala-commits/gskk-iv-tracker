#!/bin/bash
# Installs GitHub Actions runners on the VM, so that all jobs of the private repository run here for free.
# Run by .github/workflows/live-server.yml, only while the repository is private:
#   sudo bash /tmp/runners.sh <owner/repo> <how many>      (the registration token comes on standard input)
# Safe to run again: runners that are already there stay.
set -euo pipefail
REPO="$1"; N="${2:-6}"
read -r TOKEN
[ -n "$TOKEN" ] || { echo "no registration token"; exit 1; }
export DEBIAN_FRONTEND=noninteractive

apt-get install -y -q git gh jq curl tar zstd unzip build-essential >/dev/null
id ghrunner >/dev/null 2>&1 || useradd --create-home --shell /bin/bash ghrunner
chown -R ghrunner:ghrunner /srv/gskk.git

case "$(dpkg --print-architecture)" in arm64) ARCH=arm64;; *) ARCH=x64;; esac
VER=$(curl -fsSL https://api.github.com/repos/actions/runner/releases/latest | jq -r .tag_name | tr -d v)
TGZ=/tmp/actions-runner.tar.gz
curl -fsSL -o "$TGZ" "https://github.com/actions/runner/releases/download/v$VER/actions-runner-linux-$ARCH-$VER.tar.gz"

for i in $(seq 1 "$N"); do
  D=/home/ghrunner/r$i
  if [ -f "$D/.runner" ]; then echo "runner $i: already there"; continue; fi
  install -d -o ghrunner -g ghrunner "$D"
  sudo -u ghrunner tar xzf "$TGZ" -C "$D"
  [ "$i" = 1 ] && "$D/bin/installdependencies.sh" >/dev/null
  (cd "$D" && sudo -u ghrunner ./config.sh --unattended --replace --url "https://github.com/$REPO" --token "$TOKEN" \
    --name "gskk-$i" --labels gskk --work _work >/dev/null)
  (cd "$D" && ./svc.sh install ghrunner >/dev/null && ./svc.sh start >/dev/null)
  echo "runner $i: started"
done
rm -f "$TGZ"
