#!/bin/bash
# New, dedicated Debian or Ubuntu VM only. Never source user-supplied configuration.
set -euo pipefail
export LC_ALL=C.UTF-8 PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 022
cd -- "$(dirname -- "$0")"
base=/srv/ai-office
units=/etc/systemd/system
mode=${1:-plan}
case "$mode" in
  plan|install|verify|container-test) ;;
  *) echo 'Usage: bash install.sh plan|install|verify'; exit 2;;
esac
. /etc/os-release
case "$ID:$VERSION_ID" in
  ubuntu:24.04) major=16; py=3.12 ;;
  debian:13)    major=17; py=3.13 ;;
  ubuntu:26.04) major=18; py=3.14 ;;
  *) echo 'Supported: Debian 13, Ubuntu 24.04 LTS or Ubuntu 26.04 LTS'; exit 1 ;;
esac
[[ $(uname -m) = x86_64 ]] || { echo 'Need amd64'; exit 1; }
pg=/usr/lib/postgresql/$major/bin
echo "Platform: $ID $VERSION_ID amd64, Python $py, PostgreSQL $major"
if [[ $mode == container-test ]]; then
  [[ -f /.dockerenv && ! -d /run/systemd/system ]] || exit 2
else
  [[ -d /run/systemd/system ]] || { echo 'Need a booted systemd host'; exit 1; }
fi
if [[ $mode == verify ]]; then exec bash verify.sh; fi
if [[ -f "$base/.office-ready" ]]; then
  echo 'Office already installed. No reconfiguration.'
  if [[ $mode == install ]]; then exec bash verify.sh; fi
  exit 0
fi
founders=(ai-first ai-second)
staff=(ai-lead ai-analyst ai-techlead ai-architect ai-finlead ai-finance)
users=(ai-pg ai-vault "${founders[@]}" "${staff[@]}")
for user in "${users[@]}" vote-first vote-second; do
  if getent passwd "$user" >/dev/null || [[ -e /home/$user || -L /home/$user ]]; then echo "Reserved user/home: $user"; exit 1; fi
done
for group in ai-office ai-docs "${users[@]}"; do
  if getent group "$group" >/dev/null; then echo "Existing group: $group"; exit 1; fi
done
for location in "$base" /run/ai-office-db "$units"/{ai-office-db.service,vault6.socket,vault6.service,office-*,ai-office-*} /var/lib/postgresql/*/*/PG_VERSION /etc/postgresql/*/*/postgresql.conf; do
  if [[ -e "$location" || -L "$location" ]]; then echo "Occupied: $location"; exit 1; fi
done
echo 'Plan: dedicated PostgreSQL (peer, no TCP), two operators, six isolated workers, 13 Git areas, Codex CLI, local sockets, timers and background services.'
if [[ $mode == plan ]]; then exit 0; fi
[[ $EUID -eq 0 ]] || { echo 'Run installation as root'; exit 1; }
if [[ $mode == install ]]; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update
  apt-get install -y --no-install-recommends ca-certificates git python3 python3-venv postgresql-common libpq5 nodejs npm openssh-client
  # Avoid creating an unrequested distribution-managed cluster on a fresh VM.
  conf=/etc/postgresql-common/createcluster.d/90-office-install.conf
  install -d /etc/postgresql-common/createcluster.d
  [[ ! -e $conf && ! -L $conf ]]
  printf 'create_main_cluster = false\n' > "$conf"
  trap 'unlink "$conf"' EXIT
  apt-get install -y --no-install-recommends "postgresql-$major" "postgresql-client-$major"
  unlink "$conf"
  trap - EXIT
fi
python3 -I -B update.py validate
test -x "$pg/initdb"
[[ $(readlink -f /usr/bin/python3) == "/usr/bin/python$py" ]] || { echo 'Unexpected default Python interpreter'; exit 1; }
groupadd --system ai-office
groupadd --system ai-docs
for u in ai-pg ai-vault "${staff[@]}"; do
  useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$u"
done
for u in "${founders[@]}"; do
  useradd -m -U -s /bin/bash -G ai-office,ai-docs "$u"
  chmod 700 "/home/$u"
  for dir in .local .local/bin .cache .codex .ssh; do install -d -o "$u" -g "$u" -m700 "/home/$u/$dir"; done
done
install -d -m755 "$base"
cp -R runtime/. "$base/"
chmod -R u=rwX,go=rX "$base"
chmod 755 "$base"/operations-v1/{office,staff,office-chat,office-models,office-flow}
install -d -o ai-pg -g ai-pg -m700 "$base/postgresql"
install -d -o ai-vault -g ai-docs -m2750 "$base/document-store"
install -d -m700 "$base"/{first,second}
install -d -m700 "$base"/{first,second}/hook-state-v1
python3 -m venv "$base/access-v1/venv"
"$base/access-v1/venv/bin/python" -m pip install --only-binary=:all: --disable-pip-version-check -r requirements.lock
ln -s "$base/access-v1/venv" "$base/mcp-v1/venv"
npm install --prefix "$base/cli" --no-fund --no-audit --ignore-scripts @openai/codex@0.180.0
python3 -I setup.py "$major"
chgrp -R ai-docs "$base/Компания" "$base/Репозитории"
chmod -R o-rwx "$base/Компания" "$base/Репозитории"
for u in "${founders[@]}"; do
  chown -R "$u:$u" "$base/${u#ai-}"
  ln -s "$base/cli/node_modules/.bin/codex" "/home/$u/.local/bin/codex"
  runuser -u "$u" -- "/home/$u/.local/bin/codex" --version
  for repo in "$base"/Репозитории/*.git; do
    runuser -u "$u" -- git config --global --add safe.directory "$repo"
  done
done
cd /
runuser -u ai-pg -- "$pg/initdb" -D "$base/postgresql" --no-instructions --auth-local=peer --auth-host=reject --encoding=UTF8 --locale=C.UTF-8
cd - >/dev/null
if [[ $mode == install ]]; then
  systemctl daemon-reload
  systemctl enable --now ai-office-db.service
else
  install -d -o ai-pg -g ai-office -m750 /run/ai-office-db
  runuser -u ai-pg -- "$pg/pg_ctl" -D "$base/postgresql" -l "$base/postgresql/test.log" -o "-h '' -k /run/ai-office-db -p 55439" -w start
fi
bash database.sh
printf '2.1.0\n' > "$base/.office-version"
if [[ $mode == install ]]; then
  mapfile -t socket_units < "$base/sockets.list"
  systemctl enable --now "${socket_units[@]}" office-background@ai-{first,second}.service office-models@ai-{first,second}.timer
  bash verify.sh
else
  bash verify.sh container-test
fi
touch "$base/.office-ready"
echo "Office installed. SSH provisioning, personal login, hook trust and live model checks remain."
