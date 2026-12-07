-- Candidate migration; apply only to a fresh isolated database as a migration identity.
BEGIN;
CREATE ROLE omega_task_service NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE SCHEMA omega_task_runtime;
REVOKE ALL ON SCHEMA omega_task_runtime FROM PUBLIC;
CREATE TABLE omega_task_runtime.tasks (
 task_id uuid PRIMARY KEY, owner_id varchar(64) NOT NULL, goal varchar(4096) NOT NULL,
 plan jsonb NOT NULL CHECK(jsonb_typeof(plan)='object'),
 stage text NOT NULL DEFAULT 'PENDING' CHECK(stage IN ('PENDING','PLAN','APPLY','TEST','AUDIT','SUCCEEDED','FAILED','HALTED_APPROVAL')),
 max_steps integer NOT NULL CHECK(max_steps BETWEEN 1 AND 4), max_retries integer NOT NULL CHECK(max_retries BETWEEN 0 AND 5),
 step_count integer NOT NULL DEFAULT 0 CHECK(step_count BETWEEN 0 AND max_steps),
 retry_count integer NOT NULL DEFAULT 0 CHECK(retry_count>=0),
 budget_minor_units bigint NOT NULL CHECK(budget_minor_units BETWEEN 0 AND 1000000000000),
 spent_minor_units bigint NOT NULL DEFAULT 0 CHECK(spent_minor_units BETWEEN 0 AND budget_minor_units),
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE omega_task_runtime.events (event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 task_id uuid NOT NULL REFERENCES omega_task_runtime.tasks, from_stage text NOT NULL, to_stage text NOT NULL,
 outcome text NOT NULL, recorded_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE omega_task_runtime.nonces (nonce varchar(64) PRIMARY KEY CHECK(nonce ~ '^[a-f0-9]{32,64}$'),
 task_id uuid NOT NULL REFERENCES omega_task_runtime.tasks, consumed_at timestamptz NOT NULL DEFAULT now());
REVOKE ALL ON ALL TABLES IN SCHEMA omega_task_runtime FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA omega_task_runtime FROM PUBLIC;
GRANT USAGE ON SCHEMA omega_task_runtime TO omega_task_service;
GRANT SELECT ON omega_task_runtime.tasks,omega_task_runtime.events,omega_task_runtime.nonces TO omega_task_service;
GRANT INSERT(task_id,owner_id,goal,plan,max_steps,max_retries,budget_minor_units), UPDATE(stage,step_count,retry_count,spent_minor_units,updated_at) ON omega_task_runtime.tasks TO omega_task_service;
GRANT INSERT(task_id,from_stage,to_stage,outcome) ON omega_task_runtime.events TO omega_task_service;
GRANT INSERT(nonce,task_id) ON omega_task_runtime.nonces TO omega_task_service;
COMMIT;
