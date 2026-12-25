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
-- Name: authority; Type: SCHEMA; Schema: -; Owner: office_gate_owner
--

CREATE SCHEMA authority;


ALTER SCHEMA authority OWNER TO office_gate_owner;

--
-- Name: office; Type: SCHEMA; Schema: -; Owner: office_memory_owner
--

CREATE SCHEMA office;


ALTER SCHEMA office OWNER TO office_memory_owner;

--
-- Name: check_revision(); Type: FUNCTION; Schema: authority; Owner: office_gate_owner
--

CREATE FUNCTION authority.check_revision() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'pg_temp'
    AS $$
BEGIN
 IF NOT EXISTS(SELECT FROM office.events e WHERE e.id=NEW.assignment_id AND
 e.version=CASE WHEN NEW.draft IS NULL THEN 1 ELSE 2 END)
 THEN RAISE EXCEPTION 'verification_required'; END IF;
 RETURN NEW;
END $$;


ALTER FUNCTION authority.check_revision() OWNER TO office_gate_owner;

--
-- Name: decide(uuid, uuid, bigint, text, text); Type: FUNCTION; Schema: authority; Owner: office_decision_owner
--

CREATE FUNCTION authority.decide(sid uuid, did uuid, aid bigint, choice text, note text) RETURNS jsonb
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'authority', 'pg_temp'
    SET lock_timeout TO '5s'
    AS $$
DECLARE
 who name:=CASE session_user WHEN 'vote-first' THEN 'ai-first' WHEN 'vote-second' THEN 'ai-second' WHEN 'ai-first' THEN 'ai-first' WHEN 'ai-second' THEN 'ai-second' END;
 card authority.founder_queue%ROWTYPE; old authority.decisions%ROWTYPE;
 proj text; tag text; receipt uuid:=gen_random_uuid(); jid bigint; failure text;
BEGIN
 BEGIN
 IF who IS NULL OR current_setting('transaction_isolation')<>'read committed' OR
 NOT EXISTS(SELECT FROM office.people WHERE login=who AND enabled)
 THEN RAISE EXCEPTION 'founder_disabled'; END IF;
 IF choice IS NULL OR choice NOT IN ('accepted','rejected','cancelled') OR note IS NULL
 OR length(btrim(note)) NOT BETWEEN 1 AND 500 OR note ~ '[[:cntrl:]]' THEN RAISE EXCEPTION 'bad_decision'; END IF;
 PERFORM pg_advisory_xact_lock(5201,5);
 SELECT * INTO old FROM decisions WHERE stage=sid;
 IF FOUND THEN
  IF (old.draft,old.assignment_id,old.verdict,old.channel,old.reason) IS NOT DISTINCT FROM
    (did,aid,choice,session_user,note) THEN
   RETURN jsonb_build_object('state',old.verdict,'ticket',old.ticket,'replayed',true);
  END IF;
  RAISE EXCEPTION 'already_closed';
 END IF;
 SELECT project,label INTO proj,tag FROM stages WHERE id=sid AND closed_at IS NULL;
 IF NOT FOUND THEN RAISE EXCEPTION 'no_open_stage'; END IF;
 PERFORM pg_advisory_xact_lock(1102,hashtext(jsonb_build_array(proj,'assignment',tag)::text));
 PERFORM pg_advisory_xact_lock(1102,hashtext(jsonb_build_array(proj,'project','passport')::text));
 PERFORM pg_advisory_xact_lock(1102,hashtext(jsonb_build_array(e.project,e.kind,e.object_key)::text))
 FROM permits p JOIN office.events e ON e.id=p.event_id WHERE p.stage_id=sid AND p.parent_id IS NULL;
 SELECT * INTO card FROM founder_queue WHERE stage=sid AND assignment_id=aid AND (draft IS NOT DISTINCT FROM did OR (choice='cancelled' AND did IS NULL AND revision=1));
 IF NOT FOUND THEN RAISE EXCEPTION 'card_changed'; END IF;
 IF (choice='cancelled')<>(did IS NULL) OR (did IS NULL AND card.revision<>1) OR (did IS NOT NULL AND card.revision<>2)
 THEN RAISE EXCEPTION 'draft_required'; END IF;
 IF choice='accepted' AND NOT card.eligible THEN RAISE EXCEPTION 'stale_or_revoked'; END IF;
 IF did IS NOT NULL THEN
  UPDATE submissions SET verdict=choice,reviewer=who,reviewed_at=clock_timestamp()
  WHERE id=did AND verdict IS NULL AND permit_id=card.child;
  IF NOT FOUND THEN RAISE EXCEPTION 'already_reviewed'; END IF;
 ELSE
  UPDATE submissions d SET verdict='rejected',reviewer=who,reviewed_at=clock_timestamp()
  FROM permits p WHERE p.id=d.permit_id AND p.stage_id=sid AND d.verdict IS NULL AND d.category='draft';
 END IF;
 UPDATE stages SET closed_at=clock_timestamp() WHERE id=sid AND closed_at IS NULL;
 IF NOT FOUND THEN RAISE EXCEPTION 'already_closed'; END IF;
 INSERT INTO office.events(actor,request_id,project,kind,object_key,base_version,version,previous_id,summary,reason,details,extra)
 VALUES(who,receipt,proj,'assignment',tag,card.revision,card.revision+1,aid,
 CASE choice WHEN 'accepted' THEN 'Черновик принят' WHEN 'rejected' THEN 'Черновик возвращён' ELSE 'Поручение отменено' END
 || CASE WHEN session_user IN ('ai-first','ai-second') THEN ' через Codex. ' ELSE ' через SSH. ' END ||'Этап закрыт. '||note,note,
 jsonb_build_object('stage',sid,'draft',did,'source',card.source_id,'decision',choice,'reviewer',who,
 'channel',session_user,'ticket',receipt,'initiator',card.owner_login),ARRAY[]::text[]) RETURNING id INTO jid;
 INSERT INTO office.delivery(recipient,event_id,route)
 SELECT login,jid,CASE WHEN login=who THEN 'author' ELSE 'required' END FROM office.people WHERE enabled;
 INSERT INTO decisions(stage,draft,ticket,source_id,assignment_id,verdict,founder,channel,reason,journal_id)
 VALUES(sid,did,receipt,card.source_id,aid,choice,who,session_user,note,jid);
 EXCEPTION WHEN raise_exception THEN failure:=SQLERRM;
 END;
 INSERT INTO audit(actor,action,allowed,code,reason,reference)
 VALUES(session_user,'founder_decision',failure IS NULL,coalesce(failure,choice),left(note,500),sid);
 IF failure IS NOT NULL THEN RETURN jsonb_build_object('state','blocked','code',failure); END IF;
 RETURN jsonb_build_object('state',choice,'ticket',receipt,'journal_id',jid);
END $$;


ALTER FUNCTION authority.decide(sid uuid, did uuid, aid bigint, choice text, note text) OWNER TO office_decision_owner;

--
-- Name: enforce_department(); Type: FUNCTION; Schema: authority; Owner: office_gate_owner
--

CREATE FUNCTION authority.enforce_department() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'authority', 'pg_temp'
    AS $$
DECLARE s stages%ROWTYPE; route departments%ROWTYPE; doc jsonb; target text;
BEGIN
 SELECT * INTO STRICT s FROM stages WHERE id=NEW.stage_id;
 IF s.label NOT LIKE 'coord-%' AND NEW.worker IN ('ai-analyst','ai-lead')
 AND NOT EXISTS(SELECT FROM office.events WHERE id=NEW.event_id AND kind='document'
 AND summary ~ '^[[:space:]]*[{]') THEN RETURN NEW; END IF;
 IF s.label LIKE 'coord-%' AND EXISTS(SELECT FROM permits p WHERE p.stage_id=NEW.stage_id
 AND (NEW.parent_id IS NULL OR p.parent_id IS NOT NULL)) THEN RAISE EXCEPTION 'duplicate_route'; END IF;
 SELECT * INTO route FROM departments WHERE lead_login=NEW.worker OR specialist=NEW.worker;
 IF NOT FOUND OR (NEW.parent_id IS NULL AND (NEW.worker<>route.lead_login OR NOT NEW.allow_delegate))
 OR (NEW.parent_id IS NOT NULL AND (NEW.worker<>route.specialist OR NEW.issuer<>route.lead_login))
 THEN RAISE EXCEPTION 'wrong_department'; END IF;
 SELECT summary::jsonb INTO doc FROM office.events WHERE id=NEW.event_id AND project=s.project AND kind='document';
 target:=CASE doc->>'schema' WHEN 'stock-v1' THEN 'analysis' WHEN 'cost-v1' THEN 'finance'
   WHEN 'brief-v1' THEN doc->>'department' END;
 IF route.code IS DISTINCT FROM target THEN RAISE EXCEPTION 'wrong_department'; END IF;
 IF current_database()='ai_office' AND NOT EXISTS(SELECT FROM coordinator_scope a
 WHERE a.project=s.project AND a.customer=s.customer AND a.event_id=NEW.event_id AND a.valid_until>=NEW.expires_at)
 THEN RAISE EXCEPTION 'source_not_authorized'; END IF;
 RETURN NEW;
END $$;


ALTER FUNCTION authority.enforce_department() OWNER TO office_gate_owner;

--
-- Name: launch_info(uuid, name, uuid); Type: FUNCTION; Schema: authority; Owner: office_gate_owner
--

CREATE FUNCTION authority.launch_info(ticket uuid, initiator name, job uuid) RETURNS jsonb
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'authority', 'pg_temp'
    AS $$
DECLARE
 who name:=session_user;
 grant_row authority.live%ROWTYPE;
 previous uuid;
BEGIN
 IF current_setting('transaction_isolation') <> 'read committed' OR ticket IS NULL OR job IS NULL
 OR initiator IS NULL OR initiator NOT IN ('ai-first','ai-second')
 OR NOT EXISTS(SELECT FROM office.people WHERE login=initiator AND enabled)
 THEN RETURN '{"allowed":false,"code":"invalid_session"}'::jsonb; END IF;
 SELECT * INTO grant_row FROM live WHERE id=ticket AND (who=initiator OR who=worker);
 IF NOT FOUND THEN
   RAISE LOG 'office launch denied actor=% permit=%',who,ticket;
   INSERT INTO audit(actor,action,permit_id,request_id,allowed,code)
    VALUES(who,'launch',ticket,job,false,'no_active_permit');
   RETURN '{"allowed":false,"code":"no_active_permit"}'::jsonb;
 END IF;
 SELECT d.id INTO previous FROM replays r JOIN submissions d ON d.id=(r.response->>'id')::uuid
   WHERE r.actor=grant_row.worker AND r.token=job AND r.operation='submit'
   AND d.author=r.actor AND d.permit_id=ticket;
 IF previous IS NULL AND EXISTS (SELECT FROM replays WHERE actor=grant_row.worker AND token=job)
 THEN RETURN '{"allowed":false,"code":"request_id_reused"}'::jsonb; END IF;
 RETURN jsonb_build_object('allowed',true,'worker',grant_row.worker,'assignment',grant_row.purpose,
    'allow_draft',grant_row.allow_draft,'previous',previous,'event_id',grant_row.event_id);
END $$;


ALTER FUNCTION authority.launch_info(ticket uuid, initiator name, job uuid) OWNER TO office_gate_owner;

--
-- Name: match_decision(); Type: FUNCTION; Schema: authority; Owner: office_gate_owner
--

CREATE FUNCTION authority.match_decision() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'pg_temp'
    AS $$
DECLARE m office.events%ROWTYPE;
BEGIN
 SELECT * INTO STRICT m FROM office.events WHERE id=NEW.assignment_id;
 IF m.details->>'stage' IS DISTINCT FROM NEW.stage::text OR
 (m.version>=2 AND m.details->>'draft' IS DISTINCT FROM NEW.draft::text) OR
 (NEW.verdict='accepted' AND m.version<>2)
 THEN RAISE EXCEPTION 'wrong_assignment'; END IF;
 RETURN NEW;
END $$;


ALTER FUNCTION authority.match_decision() OWNER TO office_gate_owner;

--
-- Name: perform(text, jsonb, uuid); Type: FUNCTION; Schema: authority; Owner: office_gate_owner
--

CREATE FUNCTION authority.perform(op text, args jsonb DEFAULT '{}'::jsonb, token uuid DEFAULT NULL::uuid) RETURNS jsonb
    LANGUAGE plpgsql SECURITY DEFINER
    SET lock_timeout TO '5s'
    SET search_path TO 'pg_catalog', 'authority', 'pg_temp'
    AS $$
DECLARE
 who name:=session_user; founder boolean; write_op boolean;
 permit uuid; ref uuid; outcome jsonb; why text; employee authority.staff%ROWTYPE;
 prior authority.replays%ROWTYPE; access_row authority.live%ROWTYPE;
 stage authority.stages%ROWTYPE; target bigint; until_at timestamptz;
 draft boolean; deleg boolean; note text; data jsonb;
BEGIN
 IF op IS NULL OR op NOT IN ('status','read','submit','request','delegate','open','close','issue','revoke','review','audit','submissions')
 THEN op:='unknown'; END IF;
 write_op:=op IN ('submit','request','delegate','open','close','issue','revoke','review');
 BEGIN
   IF current_setting('transaction_isolation')<>'read committed' OR jsonb_typeof(args) IS DISTINCT FROM 'object'
    OR octet_length(args::text)>24000 THEN RAISE EXCEPTION 'invalid_request'; END IF;
   -- Serialize gate changes with use, including revocation in already open user sessions.
   IF op IN ('read','status','audit','submissions') THEN
     PERFORM pg_advisory_xact_lock_shared(5201,5);
   ELSE
     PERFORM pg_advisory_xact_lock(5201,5);
   END IF;
   founder:=who IN ('ai-first','ai-second') AND EXISTS(SELECT FROM office.people WHERE login=who AND enabled);
   IF NOT founder AND NOT EXISTS(SELECT FROM staff WHERE login=who AND enabled) THEN RAISE EXCEPTION 'disabled'; END IF;
   IF op='unknown' THEN RAISE EXCEPTION 'unsupported'; END IF;
   permit:=(args->>'permit')::uuid;
   IF write_op THEN
     IF token IS NULL THEN RAISE EXCEPTION 'request_id_required'; END IF;
     SELECT * INTO prior FROM replays r WHERE r.actor=who AND r.token=perform.token;
     IF FOUND THEN
       IF prior.operation<>op OR prior.payload<>args THEN RAISE EXCEPTION 'request_id_reused'; END IF;
       RETURN prior.response || '{"replayed":true}'::jsonb;
     END IF;
   END IF;
   IF op IN ('open','close','issue','review','audit','submissions') AND NOT founder THEN RAISE EXCEPTION 'founder_required'; END IF;
   IF op IN ('read','submit','request','delegate') THEN
     SELECT * INTO access_row FROM live WHERE id=permit AND worker=who;
     IF NOT FOUND THEN RAISE EXCEPTION 'no_active_permit'; END IF;
   END IF;
   IF op IN ('open','close','issue','revoke','delegate','review') THEN
     note:=btrim(args->>'reason');
     IF note IS NULL OR length(note) NOT BETWEEN 1 AND 500 THEN RAISE EXCEPTION 'reason_required'; END IF;
   END IF;
   CASE op
   WHEN 'status' THEN
     SELECT coalesce(jsonb_agg(to_jsonb(x)),'[]') INTO data FROM
       (SELECT id,stage_id,project,customer,label,worker,issuer,parent_id,event_id,kind,object_key,version,
         allow_delegate,allow_draft,expires_at,purpose FROM live
         WHERE founder OR worker=who ORDER BY issued_at DESC LIMIT 50) x;
     outcome:=jsonb_build_object('permits',data,'user',who);
     IF founder THEN
       SELECT coalesce(jsonb_agg(to_jsonb(x)),'[]') INTO data FROM
         (SELECT id,project,customer,label,owner_login,opened_at FROM stages WHERE closed_at IS NULL ORDER BY opened_at DESC LIMIT 50) x;
       outcome:=outcome || jsonb_build_object('stages',data);
     END IF;
   WHEN 'open' THEN
     INSERT INTO stages(project,customer,label,owner_login)
      SELECT project,customer,args->>'stage',who FROM office.projects WHERE project=args->>'project'
        AND customer=args->>'customer' RETURNING id INTO ref;
     IF NOT FOUND THEN RAISE EXCEPTION 'project_mismatch'; END IF;
   WHEN 'close' THEN
     UPDATE stages SET closed_at=clock_timestamp() WHERE id=(args->>'stage_id')::uuid AND closed_at IS NULL RETURNING id INTO ref;
     IF NOT FOUND THEN RAISE EXCEPTION 'stage_not_open'; END IF;
   WHEN 'issue','delegate' THEN
     SELECT * INTO employee FROM staff WHERE login::text=args->>'worker' AND enabled;
     IF NOT FOUND THEN RAISE EXCEPTION 'unknown_worker'; END IF;
     until_at:=(args->>'expires')::timestamptz;
     draft:=coalesce((args->>'draft')::boolean,false);
     deleg:=coalesce((args->>'delegate')::boolean,false);
     IF (draft AND NOT employee.may_draft) OR (deleg AND NOT employee.may_delegate) THEN RAISE EXCEPTION 'role_limit'; END IF;
     IF op='issue' THEN
       IF permit IS NOT NULL THEN RAISE EXCEPTION 'invalid_parent'; END IF;
       SELECT * INTO stage FROM stages WHERE id=(args->>'stage_id')::uuid AND closed_at IS NULL;
       IF NOT FOUND THEN RAISE EXCEPTION 'stage_not_open'; END IF;
       target:=(args->>'event_id')::bigint;
       IF NOT EXISTS(SELECT FROM office.events e JOIN office.projects c ON c.project=e.project
         WHERE e.id=target AND e.version IS NOT NULL AND e.project=stage.project AND c.customer=stage.customer
          AND e.kind IN ('fact','document','task') AND NOT EXISTS
            (SELECT FROM office.events n WHERE n.project=e.project AND n.kind=e.kind
              AND n.object_key=e.object_key AND n.version>e.version))
       THEN RAISE EXCEPTION 'resource_not_eligible'; END IF;
     ELSE
       IF NOT access_row.allow_delegate OR employee.supervisor IS DISTINCT FROM who OR deleg
         OR (draft AND NOT access_row.allow_draft) OR until_at>access_row.expires_at OR args ?| ARRAY['stage_id','event_id','project','customer']
       THEN RAISE EXCEPTION 'delegation_limit'; END IF;
       stage.id:=access_row.stage_id; target:=access_row.event_id;
     END IF;
     IF EXISTS(SELECT FROM permits p JOIN stages old_stage ON old_stage.id=p.stage_id
       JOIN stages chosen ON chosen.id=stage.id WHERE p.worker=employee.login
       AND (old_stage.project,old_stage.customer) IS DISTINCT FROM (chosen.project,chosen.customer))
     THEN RAISE EXCEPTION 'separate_staff_identity_required'; END IF;
     INSERT INTO permits(stage_id,worker,issuer,parent_id,event_id,allow_draft,allow_delegate,purpose,expires_at)
     VALUES(stage.id,employee.login,who,permit,target,draft,deleg,note,until_at) RETURNING id INTO ref;
   WHEN 'revoke' THEN
     UPDATE permits SET revoked_at=clock_timestamp() WHERE id=permit AND (founder OR issuer=who)
      AND revoked_at IS NULL RETURNING id INTO ref;
     IF NOT FOUND THEN RAISE EXCEPTION 'not_revocable'; END IF;
   WHEN 'read' THEN
     RAISE LOG 'office resource read actor=% permit=% event=%',who,permit,access_row.event_id;
     outcome:=jsonb_build_object('event_id',access_row.event_id,'summary',access_row.summary,
       'project',access_row.project,'version',access_row.version,'kind',access_row.kind,'key',access_row.object_key);
   WHEN 'submit','request' THEN
     IF op='submit' AND NOT access_row.allow_draft THEN RAISE EXCEPTION 'read_only'; END IF;
     INSERT INTO submissions(permit_id,author,category,body)
      VALUES(permit,who,CASE WHEN op='submit' THEN 'draft' ELSE 'request' END,args->>'body') RETURNING id INTO ref;
   WHEN 'review' THEN
     IF args->>'verdict'='accepted' AND NOT EXISTS(
       SELECT FROM submissions d JOIN live l ON l.id=d.permit_id WHERE d.id=(args->>'submission')::uuid)
     THEN RAISE EXCEPTION 'review_needs_active_permit'; END IF;
     UPDATE submissions SET verdict=args->>'verdict',reviewer=who,reviewed_at=clock_timestamp()
      WHERE id=(args->>'submission')::uuid AND verdict IS NULL AND args->>'verdict' IN ('accepted','rejected')
      RETURNING id INTO ref;
     IF NOT FOUND THEN RAISE EXCEPTION 'not_reviewable'; END IF;
   WHEN 'audit' THEN
     SELECT coalesce(jsonb_agg(to_jsonb(x)),'[]') INTO data FROM
      (SELECT * FROM audit WHERE id<coalesce((args->>'before')::bigint,9223372036854775807)
       ORDER BY id DESC LIMIT 25) x;
     outcome:=jsonb_build_object('events',data);
   WHEN 'submissions' THEN
     SELECT coalesce(jsonb_agg(to_jsonb(x)),'[]') INTO data FROM
      (SELECT d.*,s.project,s.label,p.event_id FROM submissions d JOIN permits p ON p.id=d.permit_id
       JOIN stages s ON s.id=p.stage_id WHERE d.verdict IS NULL ORDER BY d.sent_at LIMIT 10) x;
     outcome:=jsonb_build_object('pending',data);
   END CASE;
   outcome:=coalesce(outcome,jsonb_build_object('id',ref)) || '{"allowed":true}'::jsonb;
   IF write_op THEN INSERT INTO replays VALUES(who,token,op,args,outcome); END IF;
 EXCEPTION WHEN raise_exception THEN why:=SQLERRM;
 WHEN data_exception OR integrity_constraint_violation THEN why:='invalid_arguments';
 END;
 IF why IS NOT NULL THEN
   outcome:=jsonb_build_object('allowed',false,'code',why);
   RAISE LOG 'office access denied actor=% operation=% reason=%',who,op,why;
 END IF;
 IF op NOT IN ('status','audit','submissions') OR why IS NOT NULL THEN
   INSERT INTO audit(actor,action,permit_id,request_id,allowed,code,reason,reference)
    VALUES(who,op,permit,token,why IS NULL,coalesce(why,'ok'),CASE WHEN why IS NULL THEN note END,ref);
 END IF;
 RETURN outcome;
END $$;


ALTER FUNCTION authority.perform(op text, args jsonb, token uuid) OWNER TO office_gate_owner;

--
-- Name: require_founder(); Type: FUNCTION; Schema: authority; Owner: office_gate_owner
--

CREATE FUNCTION authority.require_founder() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'pg_temp'
    AS $$
BEGIN
 IF current_user <> 'office_decision_owner' THEN
   RAISE EXCEPTION 'independent_confirmation_required';
 END IF;
 RETURN NEW;
END $$;


ALTER FUNCTION authority.require_founder() OWNER TO office_gate_owner;

--
-- Name: mark_event(bigint, text); Type: FUNCTION; Schema: office; Owner: office_memory_owner
--

CREATE FUNCTION office.mark_event(p_event bigint, p_action text) RETURNS timestamp with time zone
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'office', 'pg_temp'
    AS $$
DECLARE result timestamptz;
BEGIN
 PERFORM 1 FROM people WHERE login=session_user AND enabled FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'inactive user' USING ERRCODE='42501'; END IF;
 IF NOT EXISTS(SELECT FROM delivery d JOIN people a ON d.recipient=a.login
  WHERE d.event_id=p_event AND d.recipient=session_user AND a.enabled)
 THEN RAISE EXCEPTION 'no personal delivery' USING ERRCODE='42501'; END IF;
 IF p_action='done' THEN
  INSERT INTO receipts(recipient,event_id,action) VALUES(session_user,p_event,'read') ON CONFLICT DO NOTHING;
 END IF;
 INSERT INTO receipts(recipient,event_id,action) VALUES(session_user,p_event,p_action) ON CONFLICT DO NOTHING;
 SELECT marked_at INTO result FROM receipts WHERE recipient=session_user AND event_id=p_event AND action=p_action;
 RETURN result;
END $$;


ALTER FUNCTION office.mark_event(p_event bigint, p_action text) OWNER TO office_memory_owner;

--
-- Name: protect_verdict(); Type: FUNCTION; Schema: office; Owner: office_memory_owner
--

CREATE FUNCTION office.protect_verdict() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'pg_temp'
    AS $$
BEGIN
 IF current_user <> 'office_decision_owner' AND NEW.kind='assignment' AND NEW.object_key LIKE 'coord-%'
 AND (NEW.base_version>=2 OR NEW.details ?| ARRAY['decision','reviewer','ticket','channel'])
 THEN RAISE EXCEPTION 'independent_confirmation_required'; END IF;
 RETURN NEW;
END $$;


ALTER FUNCTION office.protect_verdict() OWNER TO office_memory_owner;

--
-- Name: record_event(uuid, text, text, text, integer, text, text, jsonb, text[]); Type: FUNCTION; Schema: office; Owner: office_memory_owner
--

CREATE FUNCTION office.record_event(p_request uuid, p_project text, p_kind text, p_key text, p_base integer, p_summary text, p_reason text, p_details jsonb DEFAULT '{}'::jsonb, p_extra text[] DEFAULT ARRAY[]::text[]) RETURNS TABLE(event_id bigint, outcome text, revision integer)
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'office', 'pg_temp'
    AS $$
DECLARE
 who name:=session_user;
 prior office.events%ROWTYPE;
 current_id bigint;
 current_v integer;
 saved_id bigint;
 saved_v integer;
 conflict boolean;
BEGIN
 IF NOT EXISTS(SELECT FROM people WHERE login=who AND enabled) THEN RAISE EXCEPTION 'inactive user' USING ERRCODE='42501'; END IF;
 IF current_setting('transaction_isolation') <> 'read committed' THEN
   RAISE EXCEPTION 'use read committed' USING ERRCODE='25000'; END IF;
 IF p_request IS NULL OR p_project IS NULL OR p_kind IS NULL OR p_key IS NULL OR p_base IS NULL OR p_extra IS NULL OR p_details IS NULL
 THEN RAISE EXCEPTION 'missing field'; END IF;
 -- Serialize exact retries, then serialize writers of the same object only.
 PERFORM pg_advisory_xact_lock(1101,hashtext(who::text||p_request::text));
 SELECT * INTO prior FROM events WHERE actor=who AND request_id=p_request;
 IF FOUND THEN
  IF ROW(prior.project,prior.kind,prior.object_key,prior.base_version,prior.summary,prior.reason,prior.details,prior.extra)
     IS DISTINCT FROM ROW(p_project,p_kind,p_key,p_base,p_summary,p_reason,p_details,p_extra)
  THEN RAISE EXCEPTION 'request id reused with different content' USING ERRCODE='22023'; END IF;
  RETURN QUERY SELECT prior.id,CASE WHEN prior.version IS NULL THEN 'conflict' ELSE 'accepted' END,prior.version;
  RETURN;
 END IF;
 PERFORM pg_advisory_xact_lock(1102,hashtext(jsonb_build_array(p_project,p_kind,p_key)::text));
 PERFORM 1 FROM people WHERE login=who AND enabled FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'inactive user' USING ERRCODE='42501'; END IF;
 IF EXISTS(SELECT FROM unnest(p_extra) a WHERE NOT EXISTS(SELECT FROM people WHERE login::text=a AND enabled))
 THEN RAISE EXCEPTION 'invalid recipient' USING ERRCODE='22023'; END IF;
 IF p_kind='project' THEN
   IF p_key<>'passport' THEN RAISE EXCEPTION 'invalid project key'; END IF;
   IF p_base=0 THEN
    INSERT INTO projects VALUES(p_project,p_details->>'customer',p_details->>'title') ON CONFLICT DO NOTHING;
   END IF;
 END IF;
 IF p_kind='subscription' AND (p_key<>who::text OR
    (p_details->'enabled') IS NULL OR jsonb_typeof(p_details->'enabled')<>'boolean')
 THEN RAISE EXCEPTION 'invalid subscription' USING ERRCODE='22023'; END IF;
 SELECT id,version INTO current_id,current_v FROM events
 WHERE project=p_project AND kind=p_kind AND object_key=p_key AND version IS NOT NULL
 ORDER BY version DESC LIMIT 1;
 current_v:=coalesce(current_v,0);
 IF p_base>current_v THEN RAISE EXCEPTION 'future version' USING ERRCODE='22023'; END IF;
 conflict:=current_v<>p_base;
 IF NOT conflict AND p_kind='project' THEN
   UPDATE projects SET customer=p_details->>'customer',title=p_details->>'title' WHERE project=p_project;
 END IF;
 INSERT INTO events(actor,request_id,project,kind,object_key,base_version,version,previous_id,summary,reason,details,extra)
 VALUES(who,p_request,p_project,p_kind,p_key,p_base,CASE WHEN NOT conflict THEN current_v+1 END,current_id,p_summary,p_reason,p_details,p_extra)
 RETURNING id,version INTO saved_id,saved_v;
 INSERT INTO delivery(recipient,event_id,route)
 SELECT login,saved_id,why FROM (
   SELECT a.login,CASE
    WHEN conflict THEN 'conflict'
    WHEN a.login=who THEN 'author'
    WHEN p_kind IN ('project','decision','blocker','checkpoint','assignment') THEN 'required'
    WHEN a.login::text=ANY(p_extra) THEN 'extra'
    WHEN p_kind<>'subscription' AND EXISTS(
      SELECT FROM current_memory m WHERE m.kind='subscription' AND m.project=p_project
      AND m.object_key=a.login::text AND m.details->'enabled'='true'::jsonb) THEN 'subscription'
   END AS why FROM people a WHERE a.enabled
 ) targets WHERE why IS NOT NULL;
 RETURN QUERY SELECT saved_id,CASE WHEN conflict THEN 'conflict' ELSE 'accepted' END,saved_v;
END $$;


ALTER FUNCTION office.record_event(p_request uuid, p_project text, p_kind text, p_key text, p_base integer, p_summary text, p_reason text, p_details jsonb, p_extra text[]) OWNER TO office_memory_owner;

SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: audit; Type: TABLE; Schema: authority; Owner: office_gate_owner
--

CREATE TABLE authority.audit (
    id bigint NOT NULL,
    ts timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    actor name NOT NULL,
    action text NOT NULL,
    permit_id uuid,
    request_id uuid,
    allowed boolean NOT NULL,
    code text NOT NULL,
    reason text,
    reference uuid
);


ALTER TABLE authority.audit OWNER TO office_gate_owner;

--
-- Name: audit_id_seq; Type: SEQUENCE; Schema: authority; Owner: office_gate_owner
--

ALTER TABLE authority.audit ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME authority.audit_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: departments; Type: TABLE; Schema: authority; Owner: office_gate_owner
--

CREATE TABLE authority.departments (
    code text NOT NULL,
    title text NOT NULL,
    lead_login name NOT NULL,
    specialist name NOT NULL,
    CONSTRAINT departments_check CHECK ((lead_login <> specialist))
);


ALTER TABLE authority.departments OWNER TO office_gate_owner;

--
-- Name: permits; Type: TABLE; Schema: authority; Owner: office_gate_owner
--

CREATE TABLE authority.permits (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    stage_id uuid NOT NULL,
    worker name NOT NULL,
    issuer name NOT NULL,
    parent_id uuid,
    event_id bigint NOT NULL,
    allow_draft boolean NOT NULL,
    allow_delegate boolean NOT NULL,
    purpose text NOT NULL,
    issued_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    revoked_at timestamp with time zone,
    CONSTRAINT permits_check CHECK ((isfinite(expires_at) AND (expires_at > issued_at))),
    CONSTRAINT permits_purpose_check CHECK (((length(btrim(purpose)) >= 1) AND (length(btrim(purpose)) <= 500)))
);


ALTER TABLE authority.permits OWNER TO office_gate_owner;

--
-- Name: staff; Type: TABLE; Schema: authority; Owner: office_gate_owner
--

CREATE TABLE authority.staff (
    login name NOT NULL,
    title text NOT NULL,
    enabled boolean DEFAULT true NOT NULL,
    may_delegate boolean NOT NULL,
    may_draft boolean NOT NULL,
    supervisor name
);


ALTER TABLE authority.staff OWNER TO office_gate_owner;

--
-- Name: stages; Type: TABLE; Schema: authority; Owner: office_gate_owner
--

CREATE TABLE authority.stages (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    project text NOT NULL,
    customer text NOT NULL,
    label text NOT NULL,
    owner_login name NOT NULL,
    opened_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    closed_at timestamp with time zone,
    CONSTRAINT stages_label_check CHECK (((length(btrim(label)) >= 1) AND (length(btrim(label)) <= 120)))
);


ALTER TABLE authority.stages OWNER TO office_gate_owner;

--
-- Name: events; Type: TABLE; Schema: office; Owner: office_memory_owner
--

CREATE TABLE office.events (
    id bigint NOT NULL,
    happened_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    actor name NOT NULL,
    request_id uuid NOT NULL,
    project text NOT NULL,
    kind text NOT NULL,
    object_key text NOT NULL,
    base_version integer NOT NULL,
    version integer,
    previous_id bigint,
    summary text NOT NULL,
    reason text NOT NULL,
    details jsonb NOT NULL,
    extra text[] NOT NULL,
    CONSTRAINT events_base_version_check CHECK ((base_version >= 0)),
    CONSTRAINT events_check CHECK (((version IS NULL) OR (version = (base_version + 1)))),
    CONSTRAINT events_details_check CHECK (((jsonb_typeof(details) = 'object'::text) AND (pg_column_size(details) <= 65536))),
    CONSTRAINT events_kind_check CHECK ((kind = ANY (ARRAY['project'::text, 'fact'::text, 'decision'::text, 'task'::text, 'checkpoint'::text, 'document'::text, 'assignment'::text, 'blocker'::text, 'question'::text, 'review'::text, 'subscription'::text]))),
    CONSTRAINT events_object_key_check CHECK ((((length(btrim(object_key)) >= 1) AND (length(btrim(object_key)) <= 180)) AND (object_key = btrim(object_key)))),
    CONSTRAINT events_reason_check CHECK (((length(btrim(reason)) >= 1) AND (length(btrim(reason)) <= 4000))),
    CONSTRAINT events_summary_check CHECK (((length(btrim(summary)) >= 1) AND (length(btrim(summary)) <= 2000)))
);


ALTER TABLE office.events OWNER TO office_memory_owner;

--
-- Name: people; Type: TABLE; Schema: office; Owner: office_memory_owner
--

CREATE TABLE office.people (
    login name NOT NULL,
    label text NOT NULL,
    enabled boolean DEFAULT true NOT NULL
);


ALTER TABLE office.people OWNER TO office_memory_owner;

--
-- Name: projects; Type: TABLE; Schema: office; Owner: office_memory_owner
--

CREATE TABLE office.projects (
    project text NOT NULL,
    customer text NOT NULL,
    title text NOT NULL,
    CONSTRAINT projects_customer_check CHECK (((length(btrim(customer)) >= 1) AND (length(btrim(customer)) <= 160))),
    CONSTRAINT projects_project_check CHECK ((project ~ '^[a-z0-9][a-z0-9_-]{0,62}$'::text)),
    CONSTRAINT projects_title_check CHECK (((length(btrim(title)) >= 1) AND (length(btrim(title)) <= 240)))
);


ALTER TABLE office.projects OWNER TO office_memory_owner;

--
-- Name: live; Type: VIEW; Schema: authority; Owner: office_gate_owner
--

CREATE VIEW authority.live AS
 SELECT p.id,
    p.stage_id,
    p.worker,
    p.issuer,
    p.parent_id,
    p.event_id,
    p.allow_draft,
    p.allow_delegate,
    p.purpose,
    p.issued_at,
    p.expires_at,
    p.revoked_at,
    s.project,
    s.customer,
    s.label,
    e.kind,
    e.object_key,
    e.version,
    e.summary
   FROM ((((authority.permits p
     JOIN authority.staff a ON (((a.login = p.worker) AND a.enabled)))
     JOIN authority.stages s ON (((s.id = p.stage_id) AND (s.closed_at IS NULL))))
     JOIN office.projects c ON (((c.project = s.project) AND (c.customer = s.customer))))
     JOIN office.events e ON (((e.id = p.event_id) AND (e.project = s.project) AND (e.version IS NOT NULL))))
  WHERE ((p.revoked_at IS NULL) AND (p.expires_at > clock_timestamp()) AND (NOT (EXISTS ( SELECT
           FROM office.events n
          WHERE ((n.project = e.project) AND (n.kind = e.kind) AND (n.object_key = e.object_key) AND (n.version > e.version))))) AND ((NOT p.allow_draft) OR a.may_draft) AND ((NOT p.allow_delegate) OR a.may_delegate) AND (((p.parent_id IS NULL) AND (EXISTS ( SELECT
           FROM office.people
          WHERE ((people.login = p.issuer) AND people.enabled)))) OR (EXISTS ( SELECT
           FROM ((authority.permits r
             JOIN authority.staff b ON ((b.login = r.worker)))
             JOIN office.people o ON (((o.login = r.issuer) AND o.enabled)))
          WHERE ((r.id = p.parent_id) AND (r.parent_id IS NULL) AND (r.worker = p.issuer) AND (b.login = a.supervisor) AND b.enabled AND b.may_delegate AND r.allow_delegate AND (r.stage_id = p.stage_id) AND (r.event_id = p.event_id) AND (r.revoked_at IS NULL) AND (r.expires_at >= p.expires_at) AND ((NOT p.allow_draft) OR (r.allow_draft AND b.may_draft)))))));


ALTER VIEW authority.live OWNER TO office_gate_owner;

--
-- Name: replays; Type: TABLE; Schema: authority; Owner: office_gate_owner
--

CREATE TABLE authority.replays (
    actor name NOT NULL,
    token uuid NOT NULL,
    operation text NOT NULL,
    payload jsonb NOT NULL,
    response jsonb NOT NULL
);


ALTER TABLE authority.replays OWNER TO office_gate_owner;

--
-- Name: submissions; Type: TABLE; Schema: authority; Owner: office_gate_owner
--

CREATE TABLE authority.submissions (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    permit_id uuid NOT NULL,
    author name NOT NULL,
    category text NOT NULL,
    body text NOT NULL,
    sent_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    verdict text,
    reviewer name,
    reviewed_at timestamp with time zone,
    CONSTRAINT submissions_body_check CHECK (((length(btrim(body)) >= 1) AND (length(btrim(body)) <= 4000))),
    CONSTRAINT submissions_category_check CHECK ((category = ANY (ARRAY['draft'::text, 'request'::text]))),
    CONSTRAINT submissions_verdict_check CHECK ((verdict = ANY (ARRAY['accepted'::text, 'rejected'::text])))
);


ALTER TABLE authority.submissions OWNER TO office_gate_owner;

--
-- Name: coordinator_orders; Type: VIEW; Schema: authority; Owner: office_gate_owner
--

CREATE VIEW authority.coordinator_orders WITH (security_barrier='true') AS
 SELECT issued.token AS issue_token,
    delegated.token AS delegate_token,
    submitted.token AS submit_token,
    s.label,
    s.project,
    s.customer,
    s.owner_login,
    s.id AS stage,
    s.closed_at,
    p.id AS parent,
    p.event_id,
    p.purpose,
    p.expires_at,
    p.revoked_at,
    c.id AS child,
    d.id AS draft,
    d.author,
    d.body,
    d.verdict,
    d.reviewer,
    (EXISTS ( SELECT
           FROM authority.live x
          WHERE (x.id = p.id))) AS parent_active,
    (EXISTS ( SELECT
           FROM authority.live x
          WHERE (x.id = c.id))) AS child_active,
    route.code AS department,
    route.lead_login AS manager,
    route.specialist AS employee,
    p.purpose AS instruction
   FROM (((((((authority.stages s
     JOIN authority.permits p ON (((p.stage_id = s.id) AND (p.parent_id IS NULL) AND (p.issuer = s.owner_login) AND p.allow_delegate AND p.allow_draft)))
     JOIN authority.departments route ON ((route.lead_login = p.worker)))
     JOIN authority.replays issued ON (((issued.actor = s.owner_login) AND (issued.operation = 'issue'::text) AND ((issued.response ->> 'id'::text) = (p.id)::text))))
     LEFT JOIN authority.permits c ON (((c.parent_id = p.id) AND (c.worker = route.specialist) AND (c.issuer = p.worker) AND (c.stage_id = s.id) AND (c.event_id = p.event_id) AND c.allow_draft)))
     LEFT JOIN authority.submissions d ON (((d.permit_id = c.id) AND (d.author = c.worker) AND (d.category = 'draft'::text))))
     LEFT JOIN authority.replays delegated ON (((delegated.actor = p.worker) AND (delegated.operation = 'delegate'::text) AND ((delegated.response ->> 'id'::text) = (c.id)::text))))
     LEFT JOIN authority.replays submitted ON (((submitted.actor = c.worker) AND (submitted.operation = 'submit'::text) AND ((submitted.response ->> 'id'::text) = (d.id)::text))))
  WHERE ((s.label ~~ 'coord-%'::text) AND (SESSION_USER = ANY (ARRAY['ai-first'::name, 'ai-second'::name])) AND (EXISTS ( SELECT
           FROM office.people
          WHERE ((people.login = SESSION_USER) AND people.enabled))));


ALTER VIEW authority.coordinator_orders OWNER TO office_gate_owner;

--
-- Name: coordinator_scope; Type: TABLE; Schema: authority; Owner: office_gate_owner
--

CREATE TABLE authority.coordinator_scope (
    project text NOT NULL,
    customer text NOT NULL,
    event_id bigint NOT NULL,
    valid_until timestamp with time zone NOT NULL
);


ALTER TABLE authority.coordinator_scope OWNER TO office_gate_owner;

--
-- Name: decisions; Type: TABLE; Schema: authority; Owner: office_gate_owner
--

CREATE TABLE authority.decisions (
    stage uuid NOT NULL,
    draft uuid,
    ticket uuid DEFAULT gen_random_uuid() NOT NULL,
    source_id bigint NOT NULL,
    assignment_id bigint NOT NULL,
    verdict text NOT NULL,
    founder name NOT NULL,
    channel name NOT NULL,
    reason text NOT NULL,
    journal_id bigint NOT NULL,
    decided_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    CONSTRAINT decisions_verdict_check CHECK ((verdict = ANY (ARRAY['accepted'::text, 'rejected'::text, 'cancelled'::text])))
);


ALTER TABLE authority.decisions OWNER TO office_gate_owner;

--
-- Name: decision_receipts; Type: VIEW; Schema: authority; Owner: office_gate_owner
--

CREATE VIEW authority.decision_receipts WITH (security_barrier='true') AS
 SELECT stage,
    draft,
    ticket,
    source_id,
    assignment_id,
    verdict,
    founder,
    channel,
    reason,
    journal_id,
    decided_at
   FROM authority.decisions
  WHERE ((SESSION_USER = ANY (ARRAY['ai-first'::name, 'ai-second'::name])) AND (EXISTS ( SELECT
           FROM office.people
          WHERE ((people.login = SESSION_USER) AND people.enabled))));


ALTER VIEW authority.decision_receipts OWNER TO office_gate_owner;

--
-- Name: founder_queue; Type: VIEW; Schema: authority; Owner: office_gate_owner
--

CREATE VIEW authority.founder_queue WITH (security_barrier='true') AS
 SELECT s.id AS stage,
    s.project,
    s.customer,
    s.label,
    s.owner_login,
    p.event_id AS source_id,
    e.version AS source_version,
    e.summary AS source_text,
    m.id AS assignment_id,
    m.version AS revision,
    d.id AS draft,
    d.body,
    d.author,
    c.id AS child,
    p.expires_at,
    (((m.version = 2) AND (d.id IS NOT NULL) AND ((m.details ->> 'draft'::text) = (d.id)::text) AND ((m.details ->> 'stage'::text) = (s.id)::text) AND (m.actor = s.owner_login) AND (EXISTS ( SELECT
           FROM authority.live l
          WHERE (l.id = c.id)))) IS TRUE) AS eligible
   FROM ((((((authority.stages s
     JOIN authority.permits p ON (((p.stage_id = s.id) AND (p.parent_id IS NULL) AND (p.issuer = s.owner_login) AND p.allow_delegate AND p.allow_draft)))
     JOIN authority.departments route ON ((route.lead_login = p.worker)))
     JOIN office.events e ON (((e.id = p.event_id) AND (e.project = s.project))))
     JOIN LATERAL ( SELECT events.id,
            events.version,
            events.details,
            events.actor
           FROM office.events
          WHERE ((events.project = s.project) AND (events.kind = 'assignment'::text) AND (events.object_key = s.label) AND (events.version IS NOT NULL))
          ORDER BY events.version DESC
         LIMIT 1) m ON (true))
     LEFT JOIN authority.permits c ON (((c.parent_id = p.id) AND (c.stage_id = s.id) AND (c.worker = route.specialist) AND (c.issuer = p.worker) AND (c.event_id = p.event_id))))
     LEFT JOIN authority.submissions d ON (((d.permit_id = c.id) AND (d.author = c.worker) AND (d.category = 'draft'::text))))
  WHERE ((s.closed_at IS NULL) AND (s.label ~~ 'coord-%'::text) AND (SESSION_USER = ANY (ARRAY['vote-first'::name, 'vote-second'::name, 'ai-first'::name, 'ai-second'::name])) AND (EXISTS ( SELECT
           FROM office.people
          WHERE ((people.login =
                CASE SESSION_USER
                    WHEN 'vote-first'::name THEN 'ai-first'::name
                    WHEN 'vote-second'::name THEN 'ai-second'::name
                    ELSE SESSION_USER
                END) AND people.enabled))));


ALTER VIEW authority.founder_queue OWNER TO office_gate_owner;

--
-- Name: history; Type: VIEW; Schema: office; Owner: office_memory_owner
--

CREATE VIEW office.history WITH (security_barrier='true') AS
 SELECT id,
    happened_at,
    actor,
    request_id,
    project,
    kind,
    object_key,
    base_version,
    version,
    previous_id,
    summary,
    reason,
    details,
    extra
   FROM office.events
  WHERE (EXISTS ( SELECT
           FROM office.people
          WHERE ((people.login = SESSION_USER) AND people.enabled)));


ALTER VIEW office.history OWNER TO office_memory_owner;

--
-- Name: current_memory; Type: VIEW; Schema: office; Owner: office_memory_owner
--

CREATE VIEW office.current_memory AS
 SELECT DISTINCT ON (project, kind, object_key) id,
    happened_at,
    actor,
    request_id,
    project,
    kind,
    object_key,
    base_version,
    version,
    previous_id,
    summary,
    reason,
    details,
    extra
   FROM office.history
  WHERE (version IS NOT NULL)
  ORDER BY project, kind, object_key, version DESC;


ALTER VIEW office.current_memory OWNER TO office_memory_owner;

--
-- Name: delivery; Type: TABLE; Schema: office; Owner: office_memory_owner
--

CREATE TABLE office.delivery (
    recipient name NOT NULL,
    event_id bigint NOT NULL,
    route text NOT NULL,
    CONSTRAINT delivery_route_check CHECK ((route = ANY (ARRAY['required'::text, 'extra'::text, 'subscription'::text, 'author'::text, 'conflict'::text])))
);


ALTER TABLE office.delivery OWNER TO office_memory_owner;

--
-- Name: events_id_seq; Type: SEQUENCE; Schema: office; Owner: office_memory_owner
--

ALTER TABLE office.events ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME office.events_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: receipts; Type: TABLE; Schema: office; Owner: office_memory_owner
--

CREATE TABLE office.receipts (
    recipient name NOT NULL,
    event_id bigint NOT NULL,
    action text NOT NULL,
    marked_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    CONSTRAINT receipts_action_check CHECK ((action = ANY (ARRAY['read'::text, 'done'::text])))
);


ALTER TABLE office.receipts OWNER TO office_memory_owner;

--
-- Name: inbox; Type: VIEW; Schema: office; Owner: office_memory_owner
--

CREATE VIEW office.inbox WITH (security_barrier='true') AS
 SELECT e.id,
    e.happened_at,
    e.actor,
    e.request_id,
    e.project,
    e.kind,
    e.object_key,
    e.base_version,
    e.version,
    e.previous_id,
    e.summary,
    e.reason,
    e.details,
    e.extra,
    d.route,
    r.marked_at AS read_at,
    f.marked_at AS done_at
   FROM (((office.delivery d
     JOIN office.history e ON ((e.id = d.event_id)))
     LEFT JOIN office.receipts r ON (((r.recipient = d.recipient) AND (r.event_id = d.event_id) AND (r.action = 'read'::text))))
     LEFT JOIN office.receipts f ON (((f.recipient = d.recipient) AND (f.event_id = d.event_id) AND (f.action = 'done'::text))))
  WHERE (d.recipient = SESSION_USER);


ALTER VIEW office.inbox OWNER TO office_memory_owner;

--
-- Name: registry; Type: VIEW; Schema: office; Owner: office_memory_owner
--

CREATE VIEW office.registry WITH (security_barrier='true') AS
 SELECT project,
    customer,
    title
   FROM office.projects
  WHERE (EXISTS ( SELECT
           FROM office.people
          WHERE ((people.login = SESSION_USER) AND people.enabled)));


ALTER VIEW office.registry OWNER TO office_memory_owner;

--
-- Name: audit audit_pkey; Type: CONSTRAINT; Schema: authority; Owner: office_gate_owner
--

ALTER TABLE ONLY authority.audit
    ADD CONSTRAINT audit_pkey PRIMARY KEY (id);


--
-- Name: coordinator_scope coordinator_scope_pkey; Type: CONSTRAINT; Schema: authority; Owner: office_gate_owner
--

ALTER TABLE ONLY authority.coordinator_scope
    ADD CONSTRAINT coordinator_scope_pkey PRIMARY KEY (project, customer, event_id);


--
-- Name: decisions decisions_draft_key; Type: CONSTRAINT; Schema: authority; Owner: office_gate_owner
--

ALTER TABLE ONLY authority.decisions
    ADD CONSTRAINT decisions_draft_key UNIQUE (draft);


--
-- Name: decisions decisions_pkey; Type: CONSTRAINT; Schema: authority; Owner: office_gate_owner
--

ALTER TABLE ONLY authority.decisions
    ADD CONSTRAINT decisions_pkey PRIMARY KEY (stage);


--
-- Name: decisions decisions_ticket_key; Type: CONSTRAINT; Schema: authority; Owner: office_gate_owner
--

ALTER TABLE ONLY authority.decisions
    ADD CONSTRAINT decisions_ticket_key UNIQUE (ticket);


--
-- Name: departments departments_lead_login_key; Type: CONSTRAINT; Schema: authority; Owner: office_gate_owner
--

ALTER TABLE ONLY authority.departments
    ADD CONSTRAINT departments_lead_login_key UNIQUE (lead_login);


--
-- Name: departments departments_pkey; Type: CONSTRAINT; Schema: authority; Owner: office_gate_owner
--

ALTER TABLE ONLY authority.departments
    ADD CONSTRAINT departments_pkey PRIMARY KEY (code);


--
-- Name: departments departments_specialist_key; Type: CONSTRAINT; Schema: authority; Owner: office_gate_owner
--

ALTER TABLE ONLY authority.departments
    ADD CONSTRAINT departments_specialist_key UNIQUE (specialist);


--
-- Name: permits permits_pkey; Type: CONSTRAINT; Schema: authority; Owner: office_gate_owner
--

ALTER TABLE ONLY authority.permits
    ADD CONSTRAINT permits_pkey PRIMARY KEY (id);


--
-- Name: replays replays_pkey; Type: CONSTRAINT; Schema: authority; Owner: office_gate_owner
--

ALTER TABLE ONLY authority.replays
    ADD CONSTRAINT replays_pkey PRIMARY KEY (actor, token);


--
-- Name: staff staff_pkey; Type: CONSTRAINT; Schema: authority; Owner: office_gate_owner
--

ALTER TABLE ONLY authority.staff
    ADD CONSTRAINT staff_pkey PRIMARY KEY (login);


--
-- Name: stages stages_pkey; Type: CONSTRAINT; Schema: authority; Owner: office_gate_owner
--

ALTER TABLE ONLY authority.stages
    ADD CONSTRAINT stages_pkey PRIMARY KEY (id);


--
-- Name: submissions submissions_pkey; Type: CONSTRAINT; Schema: authority; Owner: office_gate_owner
--

ALTER TABLE ONLY authority.submissions
    ADD CONSTRAINT submissions_pkey PRIMARY KEY (id);


--
-- Name: delivery delivery_pkey; Type: CONSTRAINT; Schema: office; Owner: office_memory_owner
--

ALTER TABLE ONLY office.delivery
    ADD CONSTRAINT delivery_pkey PRIMARY KEY (recipient, event_id);


--
-- Name: events events_actor_request_id_key; Type: CONSTRAINT; Schema: office; Owner: office_memory_owner
--

ALTER TABLE ONLY office.events
    ADD CONSTRAINT events_actor_request_id_key UNIQUE (actor, request_id);


--
-- Name: events events_pkey; Type: CONSTRAINT; Schema: office; Owner: office_memory_owner
--

ALTER TABLE ONLY office.events
    ADD CONSTRAINT events_pkey PRIMARY KEY (id);


--
-- Name: events events_project_kind_object_key_version_key; Type: CONSTRAINT; Schema: office; Owner: office_memory_owner
--

ALTER TABLE ONLY office.events
    ADD CONSTRAINT events_project_kind_object_key_version_key UNIQUE (project, kind, object_key, version);


--
-- Name: people people_pkey; Type: CONSTRAINT; Schema: office; Owner: office_memory_owner
--

ALTER TABLE ONLY office.people
    ADD CONSTRAINT people_pkey PRIMARY KEY (login);


--
-- Name: projects projects_pkey; Type: CONSTRAINT; Schema: office; Owner: office_memory_owner
--

ALTER TABLE ONLY office.projects
    ADD CONSTRAINT projects_pkey PRIMARY KEY (project);


--
-- Name: receipts receipts_pkey; Type: CONSTRAINT; Schema: office; Owner: office_memory_owner
--

ALTER TABLE ONLY office.receipts
    ADD CONSTRAINT receipts_pkey PRIMARY KEY (recipient, event_id, action);


--
-- Name: audit_actor; Type: INDEX; Schema: authority; Owner: office_gate_owner
--

CREATE INDEX audit_actor ON authority.audit USING btree (actor, id DESC);


--
-- Name: one_stage; Type: INDEX; Schema: authority; Owner: office_gate_owner
--

CREATE UNIQUE INDEX one_stage ON authority.stages USING btree (project, label) WHERE (closed_at IS NULL);


--
-- Name: permits_worker; Type: INDEX; Schema: authority; Owner: office_gate_owner
--

CREATE INDEX permits_worker ON authority.permits USING btree (worker, stage_id);


--
-- Name: delivery_event; Type: INDEX; Schema: office; Owner: office_memory_owner
--

CREATE INDEX delivery_event ON office.delivery USING btree (event_id);


--
-- Name: events_previous; Type: INDEX; Schema: office; Owner: office_memory_owner
--

CREATE INDEX events_previous ON office.events USING btree (previous_id);


--
-- Name: events_project_time; Type: INDEX; Schema: office; Owner: office_memory_owner
--

CREATE INDEX events_project_time ON office.events USING btree (project, id DESC);


--
-- Name: permits bound_department; Type: TRIGGER; Schema: authority; Owner: office_gate_owner
--

CREATE TRIGGER bound_department BEFORE INSERT ON authority.permits FOR EACH ROW EXECUTE FUNCTION authority.enforce_department();


--
-- Name: decisions exact_submission; Type: TRIGGER; Schema: authority; Owner: office_gate_owner
--

CREATE TRIGGER exact_submission BEFORE INSERT ON authority.decisions FOR EACH ROW EXECUTE FUNCTION authority.match_decision();


--
-- Name: stages human_close; Type: TRIGGER; Schema: authority; Owner: office_gate_owner
--

CREATE TRIGGER human_close BEFORE UPDATE OF closed_at ON authority.stages FOR EACH ROW WHEN ((old.label ~~ 'coord-%'::text)) EXECUTE FUNCTION authority.require_founder();


--
-- Name: submissions human_review; Type: TRIGGER; Schema: authority; Owner: office_gate_owner
--

CREATE TRIGGER human_review BEFORE UPDATE OF verdict, reviewer, reviewed_at ON authority.submissions FOR EACH ROW EXECUTE FUNCTION authority.require_founder();


--
-- Name: decisions require_exact_revision; Type: TRIGGER; Schema: authority; Owner: office_gate_owner
--

CREATE TRIGGER require_exact_revision BEFORE INSERT ON authority.decisions FOR EACH ROW EXECUTE FUNCTION authority.check_revision();


--
-- Name: events protect_verdict; Type: TRIGGER; Schema: office; Owner: office_memory_owner
--

CREATE TRIGGER protect_verdict BEFORE INSERT ON office.events FOR EACH ROW EXECUTE FUNCTION office.protect_verdict();


--
-- Name: decisions decisions_draft_fkey; Type: FK CONSTRAINT; Schema: authority; Owner: office_gate_owner
--

ALTER TABLE ONLY authority.decisions
    ADD CONSTRAINT decisions_draft_fkey FOREIGN KEY (draft) REFERENCES authority.submissions(id);


--
-- Name: decisions decisions_stage_fkey; Type: FK CONSTRAINT; Schema: authority; Owner: office_gate_owner
--

ALTER TABLE ONLY authority.decisions
    ADD CONSTRAINT decisions_stage_fkey FOREIGN KEY (stage) REFERENCES authority.stages(id);


--
-- Name: departments departments_lead_login_fkey; Type: FK CONSTRAINT; Schema: authority; Owner: office_gate_owner
--

ALTER TABLE ONLY authority.departments
    ADD CONSTRAINT departments_lead_login_fkey FOREIGN KEY (lead_login) REFERENCES authority.staff(login);


--
-- Name: departments departments_specialist_fkey; Type: FK CONSTRAINT; Schema: authority; Owner: office_gate_owner
--

ALTER TABLE ONLY authority.departments
    ADD CONSTRAINT departments_specialist_fkey FOREIGN KEY (specialist) REFERENCES authority.staff(login);


--
-- Name: permits permits_parent_id_fkey; Type: FK CONSTRAINT; Schema: authority; Owner: office_gate_owner
--

ALTER TABLE ONLY authority.permits
    ADD CONSTRAINT permits_parent_id_fkey FOREIGN KEY (parent_id) REFERENCES authority.permits(id);


--
-- Name: permits permits_stage_id_fkey; Type: FK CONSTRAINT; Schema: authority; Owner: office_gate_owner
--

ALTER TABLE ONLY authority.permits
    ADD CONSTRAINT permits_stage_id_fkey FOREIGN KEY (stage_id) REFERENCES authority.stages(id);


--
-- Name: permits permits_worker_fkey; Type: FK CONSTRAINT; Schema: authority; Owner: office_gate_owner
--

ALTER TABLE ONLY authority.permits
    ADD CONSTRAINT permits_worker_fkey FOREIGN KEY (worker) REFERENCES authority.staff(login);


--
-- Name: staff staff_supervisor_fkey; Type: FK CONSTRAINT; Schema: authority; Owner: office_gate_owner
--

ALTER TABLE ONLY authority.staff
    ADD CONSTRAINT staff_supervisor_fkey FOREIGN KEY (supervisor) REFERENCES authority.staff(login);


--
-- Name: submissions submissions_permit_id_fkey; Type: FK CONSTRAINT; Schema: authority; Owner: office_gate_owner
--

ALTER TABLE ONLY authority.submissions
    ADD CONSTRAINT submissions_permit_id_fkey FOREIGN KEY (permit_id) REFERENCES authority.permits(id);


--
-- Name: delivery delivery_event_id_fkey; Type: FK CONSTRAINT; Schema: office; Owner: office_memory_owner
--

ALTER TABLE ONLY office.delivery
    ADD CONSTRAINT delivery_event_id_fkey FOREIGN KEY (event_id) REFERENCES office.events(id);


--
-- Name: delivery delivery_recipient_fkey; Type: FK CONSTRAINT; Schema: office; Owner: office_memory_owner
--

ALTER TABLE ONLY office.delivery
    ADD CONSTRAINT delivery_recipient_fkey FOREIGN KEY (recipient) REFERENCES office.people(login);


--
-- Name: events events_actor_fkey; Type: FK CONSTRAINT; Schema: office; Owner: office_memory_owner
--

ALTER TABLE ONLY office.events
    ADD CONSTRAINT events_actor_fkey FOREIGN KEY (actor) REFERENCES office.people(login);


--
-- Name: events events_previous_id_fkey; Type: FK CONSTRAINT; Schema: office; Owner: office_memory_owner
--

ALTER TABLE ONLY office.events
    ADD CONSTRAINT events_previous_id_fkey FOREIGN KEY (previous_id) REFERENCES office.events(id);


--
-- Name: events events_project_fkey; Type: FK CONSTRAINT; Schema: office; Owner: office_memory_owner
--

ALTER TABLE ONLY office.events
    ADD CONSTRAINT events_project_fkey FOREIGN KEY (project) REFERENCES office.projects(project);


--
-- Name: receipts receipts_recipient_event_id_fkey; Type: FK CONSTRAINT; Schema: office; Owner: office_memory_owner
--

ALTER TABLE ONLY office.receipts
    ADD CONSTRAINT receipts_recipient_event_id_fkey FOREIGN KEY (recipient, event_id) REFERENCES office.delivery(recipient, event_id);


--
-- Name: SCHEMA authority; Type: ACL; Schema: -; Owner: office_gate_owner
--

GRANT USAGE ON SCHEMA authority TO "ai-first";
GRANT USAGE ON SCHEMA authority TO "ai-second";
GRANT USAGE ON SCHEMA authority TO "ai-lead";
GRANT USAGE ON SCHEMA authority TO "ai-analyst";
GRANT USAGE ON SCHEMA authority TO "vote-first";
GRANT USAGE ON SCHEMA authority TO "vote-second";
GRANT USAGE ON SCHEMA authority TO office_decision_owner;
GRANT USAGE ON SCHEMA authority TO "ai-techlead";
GRANT USAGE ON SCHEMA authority TO "ai-architect";
GRANT USAGE ON SCHEMA authority TO "ai-finlead";
GRANT USAGE ON SCHEMA authority TO "ai-finance";


--
-- Name: SCHEMA office; Type: ACL; Schema: -; Owner: office_memory_owner
--

GRANT USAGE ON SCHEMA office TO "ai-first";
GRANT USAGE ON SCHEMA office TO "ai-second";
GRANT USAGE ON SCHEMA office TO office_gate_owner;
GRANT USAGE ON SCHEMA office TO office_decision_owner;


--
-- Name: FUNCTION check_revision(); Type: ACL; Schema: authority; Owner: office_gate_owner
--

REVOKE ALL ON FUNCTION authority.check_revision() FROM PUBLIC;


--
-- Name: FUNCTION decide(sid uuid, did uuid, aid bigint, choice text, note text); Type: ACL; Schema: authority; Owner: office_decision_owner
--

REVOKE ALL ON FUNCTION authority.decide(sid uuid, did uuid, aid bigint, choice text, note text) FROM PUBLIC;
GRANT ALL ON FUNCTION authority.decide(sid uuid, did uuid, aid bigint, choice text, note text) TO "vote-first";
GRANT ALL ON FUNCTION authority.decide(sid uuid, did uuid, aid bigint, choice text, note text) TO "vote-second";
GRANT ALL ON FUNCTION authority.decide(sid uuid, did uuid, aid bigint, choice text, note text) TO "ai-first";
GRANT ALL ON FUNCTION authority.decide(sid uuid, did uuid, aid bigint, choice text, note text) TO "ai-second";


--
-- Name: FUNCTION enforce_department(); Type: ACL; Schema: authority; Owner: office_gate_owner
--

REVOKE ALL ON FUNCTION authority.enforce_department() FROM PUBLIC;


--
-- Name: FUNCTION launch_info(ticket uuid, initiator name, job uuid); Type: ACL; Schema: authority; Owner: office_gate_owner
--

REVOKE ALL ON FUNCTION authority.launch_info(ticket uuid, initiator name, job uuid) FROM PUBLIC;
GRANT ALL ON FUNCTION authority.launch_info(ticket uuid, initiator name, job uuid) TO "ai-lead";
GRANT ALL ON FUNCTION authority.launch_info(ticket uuid, initiator name, job uuid) TO "ai-analyst";
GRANT ALL ON FUNCTION authority.launch_info(ticket uuid, initiator name, job uuid) TO "ai-first";
GRANT ALL ON FUNCTION authority.launch_info(ticket uuid, initiator name, job uuid) TO "ai-second";
GRANT ALL ON FUNCTION authority.launch_info(ticket uuid, initiator name, job uuid) TO "ai-techlead";
GRANT ALL ON FUNCTION authority.launch_info(ticket uuid, initiator name, job uuid) TO "ai-architect";
GRANT ALL ON FUNCTION authority.launch_info(ticket uuid, initiator name, job uuid) TO "ai-finlead";
GRANT ALL ON FUNCTION authority.launch_info(ticket uuid, initiator name, job uuid) TO "ai-finance";


--
-- Name: FUNCTION match_decision(); Type: ACL; Schema: authority; Owner: office_gate_owner
--

REVOKE ALL ON FUNCTION authority.match_decision() FROM PUBLIC;


--
-- Name: FUNCTION perform(op text, args jsonb, token uuid); Type: ACL; Schema: authority; Owner: office_gate_owner
--

REVOKE ALL ON FUNCTION authority.perform(op text, args jsonb, token uuid) FROM PUBLIC;
GRANT ALL ON FUNCTION authority.perform(op text, args jsonb, token uuid) TO "ai-first";
GRANT ALL ON FUNCTION authority.perform(op text, args jsonb, token uuid) TO "ai-second";
GRANT ALL ON FUNCTION authority.perform(op text, args jsonb, token uuid) TO "ai-lead";
GRANT ALL ON FUNCTION authority.perform(op text, args jsonb, token uuid) TO "ai-analyst";
GRANT ALL ON FUNCTION authority.perform(op text, args jsonb, token uuid) TO "ai-techlead";
GRANT ALL ON FUNCTION authority.perform(op text, args jsonb, token uuid) TO "ai-architect";
GRANT ALL ON FUNCTION authority.perform(op text, args jsonb, token uuid) TO "ai-finlead";
GRANT ALL ON FUNCTION authority.perform(op text, args jsonb, token uuid) TO "ai-finance";


--
-- Name: FUNCTION require_founder(); Type: ACL; Schema: authority; Owner: office_gate_owner
--

REVOKE ALL ON FUNCTION authority.require_founder() FROM PUBLIC;


--
-- Name: FUNCTION mark_event(p_event bigint, p_action text); Type: ACL; Schema: office; Owner: office_memory_owner
--

REVOKE ALL ON FUNCTION office.mark_event(p_event bigint, p_action text) FROM PUBLIC;
GRANT ALL ON FUNCTION office.mark_event(p_event bigint, p_action text) TO "ai-first";
GRANT ALL ON FUNCTION office.mark_event(p_event bigint, p_action text) TO "ai-second";


--
-- Name: FUNCTION protect_verdict(); Type: ACL; Schema: office; Owner: office_memory_owner
--

REVOKE ALL ON FUNCTION office.protect_verdict() FROM PUBLIC;


--
-- Name: FUNCTION record_event(p_request uuid, p_project text, p_kind text, p_key text, p_base integer, p_summary text, p_reason text, p_details jsonb, p_extra text[]); Type: ACL; Schema: office; Owner: office_memory_owner
--

REVOKE ALL ON FUNCTION office.record_event(p_request uuid, p_project text, p_kind text, p_key text, p_base integer, p_summary text, p_reason text, p_details jsonb, p_extra text[]) FROM PUBLIC;
GRANT ALL ON FUNCTION office.record_event(p_request uuid, p_project text, p_kind text, p_key text, p_base integer, p_summary text, p_reason text, p_details jsonb, p_extra text[]) TO "ai-first";
GRANT ALL ON FUNCTION office.record_event(p_request uuid, p_project text, p_kind text, p_key text, p_base integer, p_summary text, p_reason text, p_details jsonb, p_extra text[]) TO "ai-second";


--
-- Name: TABLE audit; Type: ACL; Schema: authority; Owner: office_gate_owner
--

GRANT INSERT ON TABLE authority.audit TO office_decision_owner;


--
-- Name: SEQUENCE audit_id_seq; Type: ACL; Schema: authority; Owner: office_gate_owner
--

GRANT USAGE ON SEQUENCE authority.audit_id_seq TO office_decision_owner;


--
-- Name: TABLE departments; Type: ACL; Schema: authority; Owner: office_gate_owner
--

GRANT SELECT ON TABLE authority.departments TO "ai-first";
GRANT SELECT ON TABLE authority.departments TO "ai-second";


--
-- Name: TABLE permits; Type: ACL; Schema: authority; Owner: office_gate_owner
--

GRANT SELECT ON TABLE authority.permits TO office_decision_owner;


--
-- Name: TABLE stages; Type: ACL; Schema: authority; Owner: office_gate_owner
--

GRANT SELECT ON TABLE authority.stages TO office_decision_owner;


--
-- Name: COLUMN stages.closed_at; Type: ACL; Schema: authority; Owner: office_gate_owner
--

GRANT UPDATE(closed_at) ON TABLE authority.stages TO office_decision_owner;


--
-- Name: TABLE events; Type: ACL; Schema: office; Owner: office_memory_owner
--

GRANT SELECT,INSERT ON TABLE office.events TO office_gate_owner;
GRANT SELECT,INSERT ON TABLE office.events TO office_decision_owner;


--
-- Name: TABLE people; Type: ACL; Schema: office; Owner: office_memory_owner
--

GRANT SELECT ON TABLE office.people TO office_gate_owner;
GRANT SELECT ON TABLE office.people TO office_decision_owner;


--
-- Name: TABLE projects; Type: ACL; Schema: office; Owner: office_memory_owner
--

GRANT SELECT ON TABLE office.projects TO office_gate_owner;


--
-- Name: TABLE submissions; Type: ACL; Schema: authority; Owner: office_gate_owner
--

GRANT SELECT ON TABLE authority.submissions TO office_decision_owner;


--
-- Name: COLUMN submissions.verdict; Type: ACL; Schema: authority; Owner: office_gate_owner
--

GRANT UPDATE(verdict) ON TABLE authority.submissions TO office_decision_owner;


--
-- Name: COLUMN submissions.reviewer; Type: ACL; Schema: authority; Owner: office_gate_owner
--

GRANT UPDATE(reviewer) ON TABLE authority.submissions TO office_decision_owner;


--
-- Name: COLUMN submissions.reviewed_at; Type: ACL; Schema: authority; Owner: office_gate_owner
--

GRANT UPDATE(reviewed_at) ON TABLE authority.submissions TO office_decision_owner;


--
-- Name: TABLE coordinator_orders; Type: ACL; Schema: authority; Owner: office_gate_owner
--

GRANT SELECT ON TABLE authority.coordinator_orders TO "ai-first";
GRANT SELECT ON TABLE authority.coordinator_orders TO "ai-second";


--
-- Name: TABLE coordinator_scope; Type: ACL; Schema: authority; Owner: office_gate_owner
--

GRANT SELECT ON TABLE authority.coordinator_scope TO "ai-first";
GRANT SELECT ON TABLE authority.coordinator_scope TO "ai-second";


--
-- Name: TABLE decisions; Type: ACL; Schema: authority; Owner: office_gate_owner
--

GRANT SELECT,INSERT ON TABLE authority.decisions TO office_decision_owner;


--
-- Name: TABLE decision_receipts; Type: ACL; Schema: authority; Owner: office_gate_owner
--

GRANT SELECT ON TABLE authority.decision_receipts TO "ai-first";
GRANT SELECT ON TABLE authority.decision_receipts TO "ai-second";


--
-- Name: TABLE founder_queue; Type: ACL; Schema: authority; Owner: office_gate_owner
--

GRANT SELECT ON TABLE authority.founder_queue TO "vote-first";
GRANT SELECT ON TABLE authority.founder_queue TO "vote-second";
GRANT SELECT ON TABLE authority.founder_queue TO office_decision_owner;


--
-- Name: TABLE history; Type: ACL; Schema: office; Owner: office_memory_owner
--

GRANT SELECT ON TABLE office.history TO "ai-first";
GRANT SELECT ON TABLE office.history TO "ai-second";


--
-- Name: TABLE current_memory; Type: ACL; Schema: office; Owner: office_memory_owner
--

GRANT SELECT ON TABLE office.current_memory TO "ai-first";
GRANT SELECT ON TABLE office.current_memory TO "ai-second";


--
-- Name: TABLE delivery; Type: ACL; Schema: office; Owner: office_memory_owner
--

GRANT INSERT ON TABLE office.delivery TO office_gate_owner;
GRANT INSERT ON TABLE office.delivery TO office_decision_owner;


--
-- Name: SEQUENCE events_id_seq; Type: ACL; Schema: office; Owner: office_memory_owner
--

GRANT USAGE ON SEQUENCE office.events_id_seq TO office_gate_owner;
GRANT USAGE ON SEQUENCE office.events_id_seq TO office_decision_owner;


--
-- Name: TABLE inbox; Type: ACL; Schema: office; Owner: office_memory_owner
--

GRANT SELECT ON TABLE office.inbox TO "ai-first";
GRANT SELECT ON TABLE office.inbox TO "ai-second";


--
-- Name: TABLE registry; Type: ACL; Schema: office; Owner: office_memory_owner
--

GRANT SELECT ON TABLE office.registry TO "ai-first";
GRANT SELECT ON TABLE office.registry TO "ai-second";


--
-- End of schema
--
