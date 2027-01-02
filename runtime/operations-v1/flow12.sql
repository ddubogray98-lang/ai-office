CREATE SCHEMA flow12;
CREATE TABLE flow12.runs (
 id uuid PRIMARY KEY, owner name NOT NULL DEFAULT current_user, project text NOT NULL,
 label text NOT NULL, plan jsonb NOT NULL, steps jsonb NOT NULL DEFAULT '{}',
 state text NOT NULL DEFAULT 'active' CHECK(state IN ('active','complete','paused','decision','attention')),
 updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(project,label)
);
CREATE TABLE flow12.events(
 seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 id uuid REFERENCES flow12.runs NOT NULL, actor name NOT NULL DEFAULT current_user,
 happened_at timestamptz DEFAULT clock_timestamp(), info jsonb NOT NULL
);
ALTER TABLE flow12.runs ENABLE ROW LEVEL SECURITY;
CREATE POLICY watch ON flow12.runs FOR SELECT USING(true);
CREATE POLICY start ON flow12.runs FOR INSERT WITH CHECK(owner=current_user);
CREATE POLICY operate ON flow12.runs FOR UPDATE USING(owner=current_user) WITH CHECK(owner=current_user);
ALTER TABLE flow12.events ENABLE ROW LEVEL SECURITY;
CREATE POLICY history ON flow12.events FOR SELECT USING(true);
CREATE POLICY append ON flow12.events FOR INSERT WITH CHECK(actor=current_user);
GRANT USAGE ON SCHEMA flow12 TO "ai-first","ai-second";
GRANT SELECT, INSERT(id,project,label,plan),UPDATE(state,steps,updated_at) ON flow12.runs TO "ai-first","ai-second";
GRANT SELECT,INSERT(id,info) ON flow12.events TO "ai-first","ai-second";
CREATE VIEW flow12.counts AS SELECT project,state FROM public.jobs;
GRANT SELECT ON flow12.counts TO "ai-first","ai-second";
