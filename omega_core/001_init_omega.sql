-- Isolated candidate. Fresh dedicated database only; never run against an existing schema.
BEGIN;
CREATE SCHEMA schema4;
CREATE ROLE omega_core_service NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE omega_core_readonly NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
REVOKE ALL ON SCHEMA schema4 FROM PUBLIC;
CREATE TABLE schema4.core_entities (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  entity_key varchar(255) NOT NULL UNIQUE CHECK (length(entity_key) > 0),
  payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
  version integer NOT NULL DEFAULT 1 CHECK (version > 0),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE schema4.tombstone_records (
  tombstone_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  record_id uuid NOT NULL,
  entity_key varchar(255) NOT NULL,
  payload jsonb NOT NULL,
  version integer NOT NULL,
  created_at timestamptz NOT NULL,
  deleted_at timestamptz NOT NULL DEFAULT now(),
  restored_at timestamptz
);
CREATE FUNCTION schema4.capture_tombstone() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
  INSERT INTO schema4.tombstone_records(record_id,entity_key,payload,version,created_at)
  VALUES(OLD.id,OLD.entity_key,OLD.payload,OLD.version,OLD.created_at);
  RETURN OLD;
END;
$$;
CREATE TRIGGER capture_deleted BEFORE DELETE ON schema4.core_entities
FOR EACH ROW EXECUTE FUNCTION schema4.capture_tombstone();
CREATE FUNCTION schema4.restore_tombstone(p_id uuid)
RETURNS TABLE(restored_id uuid, new_version integer)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE t schema4.tombstone_records%ROWTYPE;
BEGIN
  SELECT * INTO t FROM schema4.tombstone_records WHERE tombstone_id=p_id FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'tombstone not found' USING ERRCODE='P0002'; END IF;
  IF t.restored_at IS NOT NULL THEN RAISE EXCEPTION 'already restored' USING ERRCODE='55000'; END IF;
  INSERT INTO schema4.core_entities(id,entity_key,payload,version,created_at)
  VALUES(t.record_id,t.entity_key,t.payload,t.version+1,t.created_at);
  UPDATE schema4.tombstone_records SET restored_at=now() WHERE tombstone_id=p_id;
  RETURN QUERY SELECT t.record_id,t.version+1;
END;
$$;
REVOKE ALL ON ALL TABLES IN SCHEMA schema4 FROM PUBLIC;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA schema4 FROM PUBLIC;
GRANT USAGE ON SCHEMA schema4 TO omega_core_service,omega_core_readonly;
GRANT SELECT ON schema4.core_entities TO omega_core_service,omega_core_readonly;
GRANT INSERT(entity_key,payload), DELETE ON schema4.core_entities TO omega_core_service;
GRANT SELECT(tombstone_id,record_id,restored_at) ON schema4.tombstone_records TO omega_core_service;
GRANT EXECUTE ON FUNCTION schema4.restore_tombstone(uuid) TO omega_core_service;
COMMIT;
