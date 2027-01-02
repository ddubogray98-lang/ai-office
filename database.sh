#!/bin/bash
# Run once as root, or with flow-init for the additive 2.1 migration only.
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

init_flow() {
    local migration=/srv/ai-office/operations-v1/flow12.sql
    [[ -f $migration && ! -L $migration && -s $migration ]] || return 1
    {
        cat <<'SQL'
SET LOCAL lock_timeout = '5s';
SELECT pg_advisory_xact_lock(7208, 12);
SELECT to_regnamespace('flow12') IS NULL AS needs_schema \gset
\if :needs_schema
SQL
        cat "$migration"
        printf '\n'
        cat <<'SQL'
COMMENT ON SCHEMA flow12 IS 'AI Office public 2.1';
\endif
DO $check$
BEGIN
    IF obj_description('flow12'::regnamespace, 'pg_namespace') IS DISTINCT FROM 'AI Office public 2.1'
       OR to_regclass('flow12.runs') IS NULL OR to_regclass('flow12.events') IS NULL
       OR to_regclass('flow12.counts') IS NULL THEN
        RAISE EXCEPTION 'Unexpected or incomplete flow12 schema';
    END IF;
END $check$;
INSERT INTO public.roster(code) VALUES ('05-08') ON CONFLICT (code) DO NOTHING;
SQL
    } | psql_office office_ops_v1 --single-transaction
}

if [[ $# == 1 && $1 == flow-init ]]; then
    init_flow
    exit 0
fi
[[ $# == 0 ]] || exit 2

# Verify the installed profiles before creating any PostgreSQL roles.
codes=$(python3 -I - <<'PY'
import json
import re
from pathlib import Path

profiles = json.loads(Path("/srv/ai-office/operations-v1/profiles.json").read_text(encoding="utf-8"))
if not isinstance(profiles, dict) or len(profiles) != 77 or "05-08" not in profiles:
    raise SystemExit("Expected 77 distinct Office profiles including 05-08")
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
    IF (SELECT count(*) FROM public.roster) <> 77 OR EXISTS (SELECT FROM public.jobs) THEN
        RAISE EXCEPTION 'Invalid roster or non-empty queue';
    END IF;
END $$;
SQL
} | psql_office office_ops_v1 --single-transaction
init_flow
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
