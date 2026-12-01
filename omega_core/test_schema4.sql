-- Fixtures only, on the dedicated disposable CI database. Roll back all test rows.
BEGIN;
SET LOCAL ROLE omega_core_service;
DO $$
DECLARE v_id uuid; v_tomb uuid; v_other uuid; restored record;
BEGIN
  INSERT INTO schema4.core_entities(entity_key,payload) VALUES('test-restore','{"active":true}') RETURNING id INTO v_id;
  DELETE FROM schema4.core_entities WHERE id=v_id;
  SELECT tombstone_id INTO STRICT v_tomb FROM schema4.tombstone_records WHERE record_id=v_id;
  SELECT * INTO STRICT restored FROM schema4.restore_tombstone(v_tomb);
  IF restored.restored_id <> v_id OR restored.new_version <> 2 OR NOT EXISTS (
     SELECT 1 FROM schema4.core_entities WHERE id=v_id AND payload='{"active":true}'::jsonb AND version=2
  ) THEN RAISE EXCEPTION 'restore mismatch'; END IF;
  BEGIN
    PERFORM schema4.restore_tombstone(v_tomb);
    RAISE EXCEPTION 'replay was accepted';
  EXCEPTION WHEN SQLSTATE '55000' THEN NULL;
  END;
  DELETE FROM schema4.core_entities WHERE id=v_id;
  SELECT tombstone_id INTO STRICT v_tomb FROM schema4.tombstone_records WHERE record_id=v_id AND restored_at IS NULL;
  INSERT INTO schema4.core_entities(entity_key,payload) VALUES('test-restore','{}') RETURNING id INTO v_other;
  BEGIN
    PERFORM schema4.restore_tombstone(v_tomb);
    RAISE EXCEPTION 'conflict was accepted';
  EXCEPTION WHEN unique_violation THEN NULL;
  END;
  IF EXISTS (SELECT 1 FROM schema4.tombstone_records WHERE tombstone_id=v_tomb AND restored_at IS NOT NULL)
  THEN RAISE EXCEPTION 'conflict incorrectly marked restored'; END IF;
  BEGIN
    DELETE FROM schema4.tombstone_records WHERE tombstone_id=v_tomb;
    RAISE EXCEPTION 'service tampered with tombstone';
  EXCEPTION WHEN insufficient_privilege THEN NULL;
  END;
  BEGIN
    PERFORM payload FROM schema4.tombstone_records;
    RAISE EXCEPTION 'service read protected payload';
  EXCEPTION WHEN insufficient_privilege THEN NULL;
  END;
END $$;
RESET ROLE;
SET LOCAL ROLE omega_core_readonly;
DO $$
BEGIN
  PERFORM id FROM schema4.core_entities;
  BEGIN
    DELETE FROM schema4.core_entities;
    RAISE EXCEPTION 'readonly deleted';
  EXCEPTION WHEN insufficient_privilege THEN NULL;
  END;
  BEGIN
    PERFORM schema4.restore_tombstone(gen_random_uuid());
    RAISE EXCEPTION 'readonly restored';
  EXCEPTION WHEN insufficient_privilege THEN NULL;
  END;
END $$;
ROLLBACK;
\echo SCHEMA4_RESTORE_ACL=PASS
