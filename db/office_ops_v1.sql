-- PostgreSQL 17 · schema and privileges only
SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET transaction_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: ops(text, jsonb); Type: FUNCTION; Schema: public; Owner: ai-pg
--

CREATE FUNCTION public.ops(cmd text, arg jsonb) RETURNS jsonb
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'pg_temp'
    SET "TimeZone" TO 'UTC'
    SET "DateStyle" TO 'ISO, YMD'
    AS $_$
DECLARE
    actor_name text := session_user;
    job public.jobs%ROWTYPE;
    jid uuid;
    deps uuid[];
    ts timestamptz;
    note text;
    data_out jsonb;
BEGIN
    IF actor_name NOT IN ('ai-first','ai-second') OR cmd IS NULL OR
       jsonb_typeof(arg) IS DISTINCT FROM 'object' OR octet_length(arg::text)>262144 THEN
        RAISE EXCEPTION 'invalid_request';
    END IF;
    IF cmd NOT IN ('list','stats','claim') THEN
        jid := (arg->>'id')::uuid;
        IF jid IS NULL THEN RAISE EXCEPTION 'id_required'; END IF;
    ELSIF arg <> '{}'::jsonb THEN
        RAISE EXCEPTION 'unexpected_arguments';
    END IF;

    IF cmd='get' THEN
        SELECT to_jsonb(j)-'lease' INTO STRICT data_out FROM public.jobs j WHERE j.id=jid;
        RETURN data_out;
    ELSIF cmd='list' THEN
        SELECT jsonb_build_object('items',coalesce(jsonb_agg(to_jsonb(x) ORDER BY x.updated_at DESC,x.id),'[]'))
        INTO data_out FROM (
            SELECT j.id,j.owner,j.project,j.state,j.attempt,j.priority,j.due,j.updated_at,
                   j.spec->>'code' AS code,left(j.spec->>'task',240) AS task,j.returns,
                   j.elapsed_ms,j.chars,j.depends,j.lease_until
            FROM public.jobs j ORDER BY j.updated_at DESC,j.id LIMIT 200
        ) x;
        RETURN data_out;
    ELSIF cmd='history' THEN
        SELECT jsonb_build_object('items',coalesce(jsonb_agg(to_jsonb(h) ORDER BY h.seq),'[]'))
        INTO data_out FROM public.audit h WHERE h.id=jid;
        RETURN data_out;
    ELSIF cmd='stats' THEN
        WITH buckets AS (
            SELECT j.project,j.state,count(*) AS n,
                   count(*) FILTER (WHERE j.state<>'accepted' AND j.due<statement_timestamp()) AS overdue,
                   sum(j.returns) AS returns,sum(j.attempt) AS attempts,
                   sum(j.elapsed_ms) AS elapsed_ms,sum(j.chars) AS chars
            FROM public.jobs j GROUP BY GROUPING SETS ((j.project,j.state),(j.state))
        ), totals AS (
            SELECT project,sum(n) AS total,jsonb_object_agg(state,n) AS states,
                   sum(overdue) AS overdue,sum(returns) AS returns,sum(attempts) AS attempts,
                   sum(elapsed_ms) AS elapsed_ms,sum(chars) AS chars
            FROM buckets GROUP BY project
        )
        SELECT coalesce((SELECT to_jsonb(t)-'project' FROM totals t WHERE t.project IS NULL),
                       '{"total":0,"states":{},"overdue":0,"returns":0,"attempts":0,"elapsed_ms":0,"chars":0}'::jsonb)
            || jsonb_build_object('projects',coalesce((SELECT jsonb_agg(to_jsonb(t) ORDER BY t.project)
                FROM totals t WHERE t.project IS NOT NULL),'[]')) INTO data_out;
        RETURN data_out;
    END IF;

    -- One very short critical section for transition, global slot count and journal.
    -- Model work always runs outside this transaction.
    IF current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE EXCEPTION 'read_committed_required';
    END IF;
    PERFORM pg_advisory_xact_lock(7208,1);
    ts := clock_timestamp();
    IF cmd='submit' THEN
        SELECT * INTO job FROM public.jobs WHERE id=jid;
        IF FOUND THEN
            IF job.spec<>arg OR job.owner<>actor_name THEN RAISE EXCEPTION 'id_conflict'; END IF;
            RETURN jsonb_build_object('id',jid,'state',job.state);
        END IF;
        IF NOT (arg ?& ARRAY['id','project','code','task','checks','data','priority','depends','due','depth','revision'])
           OR (arg-ARRAY['id','project','code','task','checks','data','priority','depends','due','depth','revision']) <> '{}'
           OR jsonb_typeof(arg->'project')<>'string' OR arg->>'project' !~ '^[a-z0-9][a-z0-9_-]{0,79}$'
           OR jsonb_typeof(arg->'code')<>'string'
           OR NOT EXISTS (SELECT 1 FROM public.roster r WHERE r.code=arg->>'code')
           OR arg->>'revision' IS DISTINCT FROM '2482e4e'
           OR jsonb_typeof(arg->'task')<>'string' OR length(arg->>'task')>12000 OR arg->>'task' !~ '[^[:space:]]'
           OR jsonb_typeof(arg->'checks')<>'array' OR jsonb_typeof(arg->'depends')<>'array'
           OR jsonb_typeof(arg->'data')<>'object' OR octet_length((arg->'data')::text)>131072
           OR jsonb_typeof(arg->'priority')<>'number' OR arg->>'priority' !~ '^([0-9]{1,2}|100)$'
           OR jsonb_typeof(arg->'depth')<>'number' OR arg->>'depth' !~ '^[0-2]$'
           OR jsonb_typeof(arg->'due')<>'string'
           OR arg->>'due' !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(:[0-9]{2}([.][0-9]+)?)?(Z|[+-][0-9]{2}:[0-9]{2})$'
        THEN RAISE EXCEPTION 'invalid_spec'; END IF;
        IF jsonb_array_length(arg->'checks') NOT BETWEEN 1 AND 32
           OR EXISTS (SELECT 1 FROM jsonb_array_elements(arg->'checks') AS x(v)
                      WHERE jsonb_typeof(v)<>'string' OR length(v#>>'{}')>2000 OR v#>>'{}' !~ '[^[:space:]]')
           OR jsonb_array_length(arg->'depends')>32 THEN RAISE EXCEPTION 'invalid_checklist_or_dependencies'; END IF;
        deps := ARRAY(SELECT d::uuid FROM jsonb_array_elements_text(arg->'depends') AS x(d));
        IF cardinality(deps)<>(SELECT count(*) FROM public.jobs j
                               WHERE j.id=ANY(deps) AND j.project=arg->>'project') THEN
            RAISE EXCEPTION 'invalid_dependency';
        END IF;
        INSERT INTO public.jobs(id,project,owner,spec,priority,due,depends)
        VALUES(jid,arg->>'project',actor_name,arg,(arg->>'priority')::integer,(arg->>'due')::timestamptz,deps)
        RETURNING * INTO job;
    ELSIF cmd='claim' THEN
        WITH expired AS (
            UPDATE public.jobs SET state=CASE WHEN attempt>=3 THEN 'blocked' ELSE 'queued' END,
                lease=NULL,lease_until=NULL,feedback='lease_expired',updated_at=ts
            WHERE state='running' AND lease_until<=ts RETURNING *
        )
        INSERT INTO public.audit(id,action,state,attempt,feedback)
        SELECT id,'expired',state,attempt,feedback FROM expired;
        IF (SELECT count(*) FROM public.jobs WHERE state='running')>=2 THEN RETURN '{}'::jsonb; END IF;
        SELECT j.id INTO jid FROM public.jobs j
        WHERE j.state='queued' AND j.owner=actor_name AND j.attempt<3
          AND NOT EXISTS (SELECT 1 FROM public.jobs p WHERE p.id=ANY(j.depends) AND p.state<>'accepted')
        ORDER BY j.priority DESC,j.due,j.created_at,j.id LIMIT 1 FOR UPDATE SKIP LOCKED;
        IF NOT FOUND THEN RETURN '{}'::jsonb; END IF;
        UPDATE public.jobs SET state='running',attempt=attempt+1,lease=gen_random_uuid(),
            lease_until=ts+interval '15 minutes',updated_at=ts,result=NULL WHERE id=jid RETURNING * INTO job;
    ELSE
        SELECT * INTO STRICT job FROM public.jobs WHERE id=jid FOR UPDATE;
        IF cmd IN ('finish','fail') AND
           (job.owner<>actor_name OR job.state<>'running' OR job.lease IS DISTINCT FROM (arg->>'lease')::uuid
            OR job.lease_until<=ts) THEN RAISE EXCEPTION 'invalid_lease'; END IF;
        IF cmd IN ('review','fail','pause','resume') THEN
            note := arg->>'feedback';
            IF jsonb_typeof(arg->'feedback') IS DISTINCT FROM 'string' OR length(note)>5000
               OR note !~ '[^[:space:]]' THEN RAISE EXCEPTION 'feedback_required'; END IF;
        END IF;
        CASE cmd
        WHEN 'finish' THEN
            IF jsonb_typeof(arg->'result') IS DISTINCT FROM 'object' OR arg->'result'='{}'
               OR octet_length((arg->'result')::text)>131072 THEN RAISE EXCEPTION 'invalid_result'; END IF;
            IF EXISTS (SELECT 1 FROM jsonb_each(arg->'result') AS x(k,v)
                WHERE k IN ('elapsed_ms','chars') AND (jsonb_typeof(v)<>'number' OR v::text !~ '^[0-9]{1,12}$'))
            THEN RAISE EXCEPTION 'invalid_metrics'; END IF;
            job.result := arg->'result';
            job.elapsed_ms := job.elapsed_ms+coalesce((job.result->>'elapsed_ms')::bigint,0);
            job.chars := job.chars+coalesce((job.result->>'chars')::bigint,0);
            job.state := 'review';
        WHEN 'fail' THEN
            job.state := CASE WHEN job.attempt>=3 THEN 'blocked' ELSE 'queued' END;
        WHEN 'review' THEN
            IF arg->'attempt' IS DISTINCT FROM to_jsonb(job.attempt) THEN RAISE EXCEPTION 'stale_review'; END IF;
            IF job.state<>'review' OR jsonb_typeof(arg->'accept') IS DISTINCT FROM 'boolean'
                THEN RAISE EXCEPTION 'not_reviewable'; END IF;
            IF (arg->>'accept')::boolean AND job.result->>'blocked'='true' THEN RAISE EXCEPTION 'split_required'; END IF;
            IF (arg->>'accept')::boolean THEN
                job.state := 'accepted';
            ELSE
                job.returns := job.returns+1;
                job.state := CASE WHEN job.attempt>=3 THEN 'blocked' ELSE 'queued' END;
            END IF;
        WHEN 'pause' THEN
            IF job.state NOT IN ('queued','running','review') THEN RAISE EXCEPTION 'not_pausable'; END IF;
            job.state := 'paused';
        WHEN 'resume' THEN
            IF job.state<>'paused' THEN RAISE EXCEPTION 'not_paused'; END IF;
            job.state := CASE WHEN job.result IS NOT NULL THEN 'review'
                              WHEN job.attempt>=3 THEN 'blocked' ELSE 'queued' END;
        ELSE RAISE EXCEPTION 'unknown_command';
        END CASE;
        UPDATE public.jobs SET state=job.state,lease=NULL,lease_until=NULL,updated_at=ts,
            result=CASE WHEN job.state='queued' THEN NULL ELSE job.result END,
            elapsed_ms=job.elapsed_ms,chars=job.chars,returns=job.returns,
            feedback=coalesce(note,job.feedback)
        WHERE id=jid RETURNING * INTO job;
    END IF;
    INSERT INTO public.audit(id,action,state,attempt,feedback,result)
    VALUES(job.id,cmd,job.state,job.attempt,job.feedback,CASE WHEN cmd='finish' THEN job.result END);
    IF cmd='claim' THEN RETURN to_jsonb(job); END IF;
    RETURN jsonb_build_object('id',job.id,'state',job.state);
END
$_$;


ALTER FUNCTION public.ops(cmd text, arg jsonb) OWNER TO "ai-pg";

SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: audit; Type: TABLE; Schema: public; Owner: ai-pg
--

CREATE TABLE public.audit (
    seq bigint NOT NULL,
    id uuid NOT NULL,
    at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    actor text DEFAULT SESSION_USER NOT NULL,
    action text NOT NULL,
    state text NOT NULL,
    attempt integer NOT NULL,
    feedback text NOT NULL,
    result jsonb
);


ALTER TABLE public.audit OWNER TO "ai-pg";

--
-- Name: audit_seq_seq; Type: SEQUENCE; Schema: public; Owner: ai-pg
--

ALTER TABLE public.audit ALTER COLUMN seq ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.audit_seq_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: jobs; Type: TABLE; Schema: public; Owner: ai-pg
--

CREATE TABLE public.jobs (
    id uuid NOT NULL,
    project text NOT NULL,
    owner text NOT NULL,
    spec jsonb NOT NULL,
    state text DEFAULT 'queued'::text NOT NULL,
    result jsonb,
    priority integer NOT NULL,
    due timestamp with time zone NOT NULL,
    depends uuid[] NOT NULL,
    lease uuid,
    lease_until timestamp with time zone,
    attempt integer DEFAULT 0 NOT NULL,
    feedback text DEFAULT ''::text NOT NULL,
    returns integer DEFAULT 0 NOT NULL,
    elapsed_ms bigint DEFAULT 0 NOT NULL,
    chars bigint DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    updated_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    CONSTRAINT jobs_attempt_check CHECK (((attempt >= 0) AND (attempt <= 3))),
    CONSTRAINT jobs_check CHECK (((state = 'running'::text) = (lease IS NOT NULL))),
    CONSTRAINT jobs_check1 CHECK (((state = 'running'::text) = (lease_until IS NOT NULL))),
    CONSTRAINT jobs_priority_check CHECK (((priority >= 0) AND (priority <= 100))),
    CONSTRAINT jobs_state_check CHECK ((state = ANY (ARRAY['queued'::text, 'running'::text, 'review'::text, 'accepted'::text, 'paused'::text, 'blocked'::text])))
);


ALTER TABLE public.jobs OWNER TO "ai-pg";

--
-- Name: roster; Type: TABLE; Schema: public; Owner: ai-pg
--

CREATE TABLE public.roster (
    code text NOT NULL
);


ALTER TABLE public.roster OWNER TO "ai-pg";

--
-- Name: audit audit_pkey; Type: CONSTRAINT; Schema: public; Owner: ai-pg
--

ALTER TABLE ONLY public.audit
    ADD CONSTRAINT audit_pkey PRIMARY KEY (seq);


--
-- Name: jobs jobs_pkey; Type: CONSTRAINT; Schema: public; Owner: ai-pg
--

ALTER TABLE ONLY public.jobs
    ADD CONSTRAINT jobs_pkey PRIMARY KEY (id);


--
-- Name: roster roster_pkey; Type: CONSTRAINT; Schema: public; Owner: ai-pg
--

ALTER TABLE ONLY public.roster
    ADD CONSTRAINT roster_pkey PRIMARY KEY (code);


--
-- Name: job_events; Type: INDEX; Schema: public; Owner: ai-pg
--

CREATE INDEX job_events ON public.audit USING btree (id, seq);


--
-- Name: live_leases; Type: INDEX; Schema: public; Owner: ai-pg
--

CREATE INDEX live_leases ON public.jobs USING btree (lease_until) WHERE (state = 'running'::text);


--
-- Name: ready_jobs; Type: INDEX; Schema: public; Owner: ai-pg
--

CREATE INDEX ready_jobs ON public.jobs USING btree (owner, priority DESC, due, created_at) WHERE (state = 'queued'::text);


--
-- Name: recent_jobs; Type: INDEX; Schema: public; Owner: ai-pg
--

CREATE INDEX recent_jobs ON public.jobs USING btree (updated_at DESC);


--
-- Name: audit audit_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: ai-pg
--

ALTER TABLE ONLY public.audit
    ADD CONSTRAINT audit_id_fkey FOREIGN KEY (id) REFERENCES public.jobs(id);


--
-- Name: SCHEMA public; Type: ACL; Schema: -; Owner: pg_database_owner
--

REVOKE USAGE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO "ai-first";
GRANT USAGE ON SCHEMA public TO "ai-second";


--
-- Name: FUNCTION ops(cmd text, arg jsonb); Type: ACL; Schema: public; Owner: ai-pg
--

REVOKE ALL ON FUNCTION public.ops(cmd text, arg jsonb) FROM PUBLIC;
GRANT ALL ON FUNCTION public.ops(cmd text, arg jsonb) TO "ai-first";
GRANT ALL ON FUNCTION public.ops(cmd text, arg jsonb) TO "ai-second";


--
-- End of schema
--
