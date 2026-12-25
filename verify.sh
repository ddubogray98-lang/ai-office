#!/bin/bash
set -euo pipefail
export LC_ALL=C.UTF-8
cd -- "$(dirname -- "$0")"
base=/srv/ai-office
if [[ ${1:-} == container-test ]]; then
    systemd-analyze verify /etc/systemd/system/{office-*,ai-office-db.service,vault6.*}
else
    mapfile -t sockets < "$base/sockets.list"
    systemctl is-active --quiet ai-office-db.service
    for u in "${sockets[@]}" office-background@ai-{first,second}.service office-models@ai-{first,second}.timer; do
        systemctl is-active --quiet "$u" || { echo "Inactive: $u"; exit 1; }
    done
fi
for user in ai-first ai-second; do
    runuser -u "$user" -- "$base/access-v1/venv/bin/python" -I -B - < verify.py
done
echo 'Local checks passed. Model login and real calls are separate.'
