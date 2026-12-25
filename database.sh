#!/bin/bash
# Run once as root, only against the dedicated local Office cluster.
set -euo pipefail
cd -- "$(dirname -- "$0")"
export LC_ALL=C.UTF-8
test "$(id -u)" -eq 0
major=$(< /srv/ai-office/postgresql/PG_VERSION)
[[ $major =~ ^(16|17|18)$ ]] || { echo 'Unsupported PostgreSQL cluster'; exit 1; }

psql_office() {
    local database=$1
    shift
    runuser -u ai-pg -- env -i PATH=/usr/bin:/bin LC_ALL=C.UTF-8 \
        "/usr/lib/postgresql/$major/bin/psql" -X -w -v ON_ERROR_STOP=1 -q \
        -h /run/ai-office-db -p 55439 -U ai-pg -d "$database" "$@" -f -
}

# Verify the installed profiles before creating any PostgreSQL roles.
codes=$(python3 -I - <<'PY'
import json
import re
from pathlib import Path

profiles = json.loads(Path("/srv/ai-office/operations-v1/profiles.json").read_text(encoding="utf-8"))
if not isinstance(profiles, dict) or len(profiles) != 76:
    raise SystemExit("Expected 76 distinct Office profiles")
for code, profile in sorted(profiles.items()):
    if not re.fullmatch(r"[0-9]{2}(?:-[0-9]{2})?", code) or profile["code"] != code:
        raise SystemExit("Invalid Office profile code")
    print(code)
PY
)
psql_office postgres < db/roles.sql
cat db/ai_office.sql db/bootstrap.sql | psql_office ai_office --single-transaction
{
    cat db/office_ops_v1.sql
    printf '%s\n' 'COPY public.roster (code) FROM STDIN;' "$codes" '\.'
    cat <<'SQL'
DO $$
BEGIN
    IF (SELECT count(*) FROM public.roster) <> 76 OR EXISTS (SELECT FROM public.jobs) THEN
        RAISE EXCEPTION 'Invalid roster or non-empty queue';
    END IF;
END $$;
SQL
} | psql_office office_ops_v1 --single-transaction
psql_office postgres <<'SQL'
CREATE DATABASE office_training TEMPLATE ai_office;
REVOKE ALL ON DATABASE office_training FROM PUBLIC;
GRANT CONNECT ON DATABASE office_training TO "ai-first","ai-second","ai-lead","ai-analyst",
    "ai-finlead","ai-finance","ai-techlead","ai-architect";
SQL
psql_office office_training --single-transaction <<'SQL'
SET SESSION AUTHORIZATION "ai-first";
SELECT * FROM office.record_event(gen_random_uuid(),'demo-stock','project','passport',0,
    'Учебный склад','Проверка полномочий на вымышленных данных',
    '{"customer":"demo-stock","title":"Учебный склад","executor":"installer"}'::jsonb);
SELECT * FROM office.record_event(gen_random_uuid(),'demo-stock','document','stock',0,
    '{"schema":"stock-v1","items":[{"sku":"A","on_hand":2,"reserved":0,"confirmed":0,"demand":0,"minimum":5}]}',
    'Учебная строка для проверки расчёта','{"executor":"installer"}'::jsonb);
SQL
