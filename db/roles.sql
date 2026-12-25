-- Dedicated, freshly initialized cluster. No passwords. Local peer authentication.
DO $$
BEGIN
    IF current_setting('server_version_num')::integer / 10000 NOT IN (16, 17, 18)
       OR current_user <> 'ai-pg'
       OR EXISTS (SELECT FROM pg_database WHERE datname NOT IN ('postgres','template0','template1'))
       OR EXISTS (SELECT FROM pg_roles WHERE rolname <> 'ai-pg' AND rolname !~ '^pg_')
    THEN
        RAISE EXCEPTION 'Office requires a fresh dedicated PostgreSQL 16, 17 or 18 cluster owned by ai-pg';
    END IF;
END $$;

BEGIN;
CREATE ROLE office_memory_owner NOLOGIN;
CREATE ROLE office_gate_owner NOLOGIN;
CREATE ROLE office_decision_owner NOLOGIN;
CREATE ROLE "ai-first" LOGIN;
CREATE ROLE "ai-second" LOGIN;
CREATE ROLE "vote-first" LOGIN;
CREATE ROLE "vote-second" LOGIN;
CREATE ROLE "ai-lead" LOGIN;
CREATE ROLE "ai-analyst" LOGIN;
CREATE ROLE "ai-techlead" LOGIN;
CREATE ROLE "ai-architect" LOGIN;
CREATE ROLE "ai-finlead" LOGIN;
CREATE ROLE "ai-finance" LOGIN;
REVOKE ALL ON DATABASE postgres, template1 FROM PUBLIC;
COMMIT;

CREATE DATABASE ai_office TEMPLATE template0 ENCODING 'UTF8';
REVOKE ALL ON DATABASE ai_office FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE ai_office TO "ai-first", "ai-second";
GRANT CONNECT ON DATABASE ai_office TO
    "ai-lead", "ai-analyst", "ai-techlead", "ai-architect",
    "ai-finlead", "ai-finance", "vote-first", "vote-second";

CREATE DATABASE office_ops_v1 TEMPLATE template0 ENCODING 'UTF8';
REVOKE ALL ON DATABASE office_ops_v1 FROM PUBLIC;
GRANT CONNECT ON DATABASE office_ops_v1 TO "ai-first", "ai-second";
