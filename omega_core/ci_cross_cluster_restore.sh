#!/usr/bin/env bash
# Two disposable PostgreSQL 16 service containers in GitHub Actions only.
set -euo pipefail
umask 077
export LC_ALL=C PGHOST=127.0.0.1 PGUSER=ci_admin PGPASSWORD=ci-ephemeral-only PGCONNECT_TIMEOUT=5 PGTZ=UTC
unset PGDATABASE PGPORT PGSERVICE PGSERVICEFILE PGOPTIONS PGHOSTADDR PGREQUIRESSL PGSSLKEY PGSSLCERT PGSSLROOTCERT
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted ]]
[[ "${OMEGA_RESTORE_FIXTURE:-}" == omega-two-disposable-clusters-v1 ]]
source_db=omega_schema4_disposable
target_db=omega_schema4_restore_empty
src() { psql -X -qAt -v ON_ERROR_STOP=1 -p 5432 -d "$source_db" "$@"; }
dst() { psql -X -qAt -v ON_ERROR_STOP=1 -p 5433 -d "$target_db" "$@"; }
[[ "$(src -c 'SELECT current_database()')" == "$source_db" ]]
[[ "$(dst -c 'SELECT current_database()')" == "$target_db" ]]
[[ "$(src -c 'SHOW server_version_num')" =~ ^16[0-9]{4}$ ]]
[[ "$(dst -c 'SHOW server_version_num')" =~ ^16[0-9]{4}$ ]]
source_cluster=$(src -c 'SELECT system_identifier FROM pg_control_system()')
target_cluster=$(dst -c 'SELECT system_identifier FROM pg_control_system()')
[[ "$source_cluster" =~ ^[0-9]+$ && "$target_cluster" =~ ^[0-9]+$ && "$source_cluster" != "$target_cluster" ]]
empty_check="SELECT count(*) FROM pg_namespace WHERE nspname NOT IN ('pg_catalog','information_schema','public','pg_toast') AND nspname NOT LIKE 'pg_temp_%' AND nspname NOT LIKE 'pg_toast_temp_%'"
[[ "$(src -c "$empty_check")" == 0 && "$(dst -c "$empty_check")" == 0 ]]
public_check="SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public'"
[[ "$(dst -c "$public_check")" == 0 ]]
[[ "$(dst -c "SELECT count(*) FROM pg_roles WHERE rolname IN ('omega_core_service','omega_core_readonly','omega_http')")" == 0 ]]
echo 'TWO_DISTINCT_EMPTY_POSTGRES16_CLUSTERS=PASS'
src -f omega_core/001_init_omega.sql
src -f omega_core/002_request_nonces.sql
src -f omega_core/test_schema4.sql
src -c "CREATE ROLE omega_http LOGIN PASSWORD 'ci-ephemeral-only' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS; GRANT omega_core_service TO omega_http"
src <<'SQL'
INSERT INTO schema4.core_entities(id,entity_key,payload) VALUES
('11111111-1111-4111-8111-111111111111','restore-active','{"fixture":true}'),
('22222222-2222-4222-8222-222222222222','restore-deleted','{"fixture":false}');
DELETE FROM schema4.core_entities WHERE entity_key='restore-deleted';
INSERT INTO schema4.request_nonces(device_id,nonce) VALUES('fixture-device','aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa');
SQL
snapshot() {
  "$1" <<'SQL'
SELECT 'entities:' || row_to_json(t)::text FROM (SELECT * FROM schema4.core_entities ORDER BY id) t;
SELECT 'tombstones:' || row_to_json(t)::text FROM (SELECT * FROM schema4.tombstone_records ORDER BY tombstone_id) t;
SELECT 'nonces:' || row_to_json(t)::text FROM (SELECT * FROM schema4.request_nonces ORDER BY device_id,nonce) t;
SQL
}
work=$(mktemp -d "$RUNNER_TEMP/omega-restore.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
snapshot src > "$work/source.rows"
[[ "$(wc -l < "$work/source.rows" | tr -d ' ')" == 3 ]]
pg_dump -p 5432 -d "$source_db" --schema=schema4 --format=custom --file="$work/schema4.dump"
[[ -s "$work/schema4.dump" ]]
backup_sha=$(sha256sum "$work/schema4.dump" | cut -d' ' -f1)
# Missing target roles MUST abort the single-transaction restore without leaving schema objects.
if pg_restore -p 5433 -d "$target_db" --exit-on-error --single-transaction "$work/schema4.dump" > "$work/expected-failure.log" 2>&1; then
  echo 'ERROR: restore unexpectedly accepted absent roles' >&2
  exit 1
fi
grep -Eq 'role "omega_core_(service|readonly)" does not exist' "$work/expected-failure.log"
[[ "$(dst -c "$empty_check")" == 0 ]]
[[ "$(dst -c "$public_check")" == 0 ]]
echo 'FAILED_RESTORE_ATOMIC_ROLLBACK=PASS'
dst <<'SQL'
CREATE ROLE omega_core_service NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE omega_core_readonly NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE omega_http LOGIN PASSWORD 'ci-ephemeral-only' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT omega_core_service TO omega_http;
SQL
[[ "$(sha256sum "$work/schema4.dump" | cut -d' ' -f1)" == "$backup_sha" ]]
pg_restore -p 5433 -d "$target_db" --exit-on-error --single-transaction "$work/schema4.dump"
snapshot dst > "$work/target.rows"
cmp "$work/source.rows" "$work/target.rows"
echo 'ALL_THREE_TABLES_EXACT_ROW_MATCH=PASS'
[[ "$(dst -c "SELECT count(*) FROM pg_tables WHERE schemaname='schema4'")" == 3 ]]
dst -f omega_core/test_schema4.sql
PGUSER=omega_http psql -X -qAt -v ON_ERROR_STOP=1 -p 5433 -d "$target_db" <<'SQL'
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname=current_user AND (rolsuper OR rolcreatedb OR rolcreaterole OR rolbypassrls)) THEN
    RAISE EXCEPTION 'unexpected privilege';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM schema4.core_entities WHERE entity_key='restore-active' AND payload='{"fixture":true}'::jsonb) THEN
    RAISE EXCEPTION 'missing active fixture';
  END IF;
  BEGIN
    INSERT INTO schema4.request_nonces(device_id,nonce) VALUES('fixture-device','aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa');
    RAISE EXCEPTION 'restored nonce replay accepted';
  EXCEPTION WHEN unique_violation THEN NULL;
  END;
  BEGIN
    PERFORM payload FROM schema4.tombstone_records;
    RAISE EXCEPTION 'protected tombstone payload readable';
  EXCEPTION WHEN insufficient_privilege THEN NULL;
  END;
END $$;
SQL
echo 'RESTORED_NONADMIN_ACL_AND_NONCE_REPLAY=PASS'
snapshot dst > "$work/target-after.rows"
cmp "$work/source.rows" "$work/target-after.rows"
snapshot src > "$work/source-after.rows"
cmp "$work/source.rows" "$work/source-after.rows"
echo 'SOURCE_AND_TARGET_UNCHANGED_AFTER_TESTS=PASS'
printf 'BACKUP_SHA256=%s\nSOURCE_COMMIT=%s\n' "$backup_sha" "$(git rev-parse HEAD)"
echo 'OMEGA_DISPOSABLE_CROSS_CLUSTER_RESTORE=PASS'
