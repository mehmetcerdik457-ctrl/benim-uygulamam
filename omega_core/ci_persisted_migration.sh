#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ $# -ne 3 ]]; then
    printf 'Usage: %s <OMEGA checkout> <candidate commit> <16|18>\n' "$0" >&2
    exit 2
fi

repo="$1"
candidate="$(git -C "$repo" rev-parse --verify "$2^{commit}")"
major="$3"
baseline=4ee47fcf566cd594ade2c33996637b55482a68d8
case "$major" in
    16) image=docker.io/library/postgres@sha256:f2f98726820d0342055351c6e9d36e705f5bfffb3dd53ff556325114b08afb6d ;;
    18) image=docker.io/library/postgres@sha256:0115267ab5a509022df9319c77be365cef335adb71556c75f60f5360ee247e71 ;;
    *) exit 2 ;;
esac

git -C "$repo" merge-base --is-ancestor "$baseline" "$candidate"
docker() { command docker --host=unix:///var/run/docker.sock "$@"; }
unset DOCKER_CONTEXT DOCKER_HOST DOCKER_TLS DOCKER_TLS_VERIFY DOCKER_CERT_PATH
docker image inspect "$image" >/dev/null 2>&1 || docker pull "$image"
work="$(mktemp -d)"
source_db="omega-migration-pg$major-src-${work##*.}"
rollback_db="omega-migration-pg$major-restore-${work##*.}"
cleanup() {
    docker rm -f -v "$source_db" "$rollback_db" >/dev/null 2>&1 || true
    rm -r -- "$work"
}
trap cleanup EXIT

git -C "$repo" show "$baseline:omega_core/001_init_omega.sql" > "$work/001-baseline.sql"
git -C "$repo" show "$candidate:omega_core/001_init_omega.sql" > "$work/001-candidate.sql"
git -C "$repo" show "$candidate:omega_core/002_request_nonces.sql" > "$work/002.sql"
git -C "$repo" show "$candidate:omega_core/test_schema4.sql" > "$work/schema4-assertions.sql"
cmp "$work/001-baseline.sql" "$work/001-candidate.sql"
if git -C "$repo" cat-file -e "$baseline:omega_core/002_request_nonces.sql" 2>/dev/null; then
    printf 'Unexpected baseline with nonce migration already present.\n' >&2
    exit 1
fi
printf 'BASELINE_COMMIT=%s\nCANDIDATE_COMMIT=%s\nIMAGE=%s\n' "$baseline" "$candidate" "$image"
date -u +%FT%TZ

start_fixture() {
    local container="$1" attempt
    docker run -d --pull never --network none --name "$container" \
        -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_USER=ci_admin \
        -e POSTGRES_DB=omega_migration "$image"
    for attempt in $(seq 1 45); do
        if docker exec "$container" pg_isready -h 127.0.0.1 -U ci_admin -d omega_migration >/dev/null; then
            test "$(docker inspect --format '{{.HostConfig.NetworkMode}} {{len .HostConfig.PortBindings}}' "$container")" = 'none 0'
            return
        fi
        sleep 1
    done
    docker logs "$container" >&2
    return 1
}

sql() {
    local container="$1"
    shift
    docker exec -i "$container" psql -X --no-password -U ci_admin -d omega_migration -v ON_ERROR_STOP=1 "$@"
}

snapshot() {
    sql "$1" -At <<'SQL'
SELECT jsonb_build_object(
    'entities', (SELECT jsonb_agg(to_jsonb(e) ORDER BY id) FROM schema4.core_entities e),
    'tombstones', (SELECT jsonb_agg(to_jsonb(t) ORDER BY tombstone_id) FROM schema4.tombstone_records t),
    'role_attributes', (SELECT jsonb_agg(
        jsonb_build_array(rolname, rolcanlogin, rolsuper, rolcreaterole, rolcreatedb, rolbypassrls)
        ORDER BY rolname) FROM pg_roles WHERE rolname LIKE 'omega_existing_%'),
    'writer_member', pg_has_role('omega_existing_writer', 'omega_core_service', 'MEMBER'),
    'reader_member', pg_has_role('omega_existing_reader', 'omega_core_readonly', 'MEMBER'),
    'writer_delete', has_table_privilege('omega_existing_writer', 'schema4.core_entities', 'DELETE'),
    'writer_delete_tombstone', has_table_privilege('omega_existing_writer', 'schema4.tombstone_records', 'DELETE'),
    'writer_select_deleted_payload', has_column_privilege('omega_existing_writer', 'schema4.tombstone_records', 'payload', 'SELECT'),
    'reader_select', has_table_privilege('omega_existing_reader', 'schema4.core_entities', 'SELECT'),
    'reader_insert', has_table_privilege('omega_existing_reader', 'schema4.core_entities', 'INSERT'),
    'reader_restore', has_function_privilege('omega_existing_reader', 'schema4.restore_tombstone(uuid)', 'EXECUTE')
);
SQL
}

start_fixture "$source_db"
docker exec "$source_db" postgres --version
test "$(sql "$source_db" -Atc "SELECT to_regnamespace('schema4') IS NULL")" = t
sql "$source_db" < "$work/001-baseline.sql"
sql "$source_db" <<'SQL'
CREATE ROLE omega_existing_writer NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE omega_existing_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
GRANT omega_core_service TO omega_existing_writer;
GRANT omega_core_readonly TO omega_existing_reader;
BEGIN;
SET LOCAL ROLE omega_existing_writer;
INSERT INTO schema4.core_entities(entity_key,payload)
VALUES ('legacy-active','{"fixture":true}'),('legacy-deleted','{"fixture":false}');
DELETE FROM schema4.core_entities WHERE entity_key='legacy-deleted';
COMMIT;
SQL
snapshot "$source_db" > "$work/baseline.json"
test "$(sql "$source_db" -Atc "SELECT COUNT(*) FROM schema4.core_entities WHERE entity_key = 'legacy-active'")" = 1
test "$(sql "$source_db" -Atc "SELECT COUNT(*) FROM schema4.tombstone_records WHERE entity_key = 'legacy-deleted'")" = 1
docker exec "$source_db" pg_dump -U ci_admin --format=custom --schema=schema4 omega_migration > "$work/pre-migration.dump"
test -s "$work/pre-migration.dump"
backup_digest="$(sha256sum < "$work/pre-migration.dump")"
printf 'PRE_MIGRATION_BACKUP_SHA256=%s\n' "${backup_digest%% *}"

test "$(grep -c '^COMMIT;$' "$work/002.sql")" = 1
sed '/^COMMIT;$/i SELECT 1 / 0;' "$work/002.sql" > "$work/002-intentional-test-failure.sql"
if sql "$source_db" < "$work/002-intentional-test-failure.sql" > "$work/expected-failure.log" 2>&1; then
    printf 'Deliberately failed migration unexpectedly committed.\n' >&2
    exit 1
fi
grep -q 'division by zero' "$work/expected-failure.log"
test "$(sql "$source_db" -Atc "SELECT to_regclass('schema4.request_nonces') IS NULL")" = t
snapshot "$source_db" > "$work/after-failure.json"
cmp "$work/baseline.json" "$work/after-failure.json"
printf 'FAILED_ADDITIVE_MIGRATION_ATOMIC_ROLLBACK=PASS\n'

sql "$source_db" < "$work/002.sql"
snapshot "$source_db" > "$work/after-upgrade.json"
cmp "$work/baseline.json" "$work/after-upgrade.json"
sql "$source_db" < "$work/schema4-assertions.sql"
test "$(sql "$source_db" -Atc "SELECT has_table_privilege('omega_existing_writer','schema4.request_nonces','DELETE')")" = f
test "$(sql "$source_db" -Atc "SELECT has_table_privilege('omega_existing_reader','schema4.request_nonces','SELECT')")" = f
sql "$source_db" <<'SQL'
SET ROLE omega_existing_writer;
INSERT INTO schema4.request_nonces(device_id,nonce) VALUES ('existing-writer','0123456789abcdef0123456789abcdef');
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM schema4.request_nonces
        WHERE device_id='existing-writer' AND nonce='0123456789abcdef0123456789abcdef'
    ) THEN
        RAISE EXCEPTION 'nonce not visible to authorized role';
    END IF;
    BEGIN
        INSERT INTO schema4.request_nonces(device_id,nonce) VALUES ('existing-writer','0123456789abcdef0123456789abcdef');
        RAISE EXCEPTION 'duplicate nonce inserted';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
END $$;
SQL
printf 'PERSISTED_ROWS_EXISTING_ROLES_AND_NONCE_UPGRADE=PASS\n'

if sql "$source_db" < "$work/002.sql" > "$work/expected-reapply.log" 2>&1; then
    printf 'Duplicate migration unexpectedly committed.\n' >&2
    exit 1
fi
grep -q 'already exists' "$work/expected-reapply.log"
test "$(sql "$source_db" -Atc 'SELECT COUNT(*) FROM schema4.request_nonces')" = 1
snapshot "$source_db" > "$work/after-reapply.json"
cmp "$work/baseline.json" "$work/after-reapply.json"
printf 'REAPPLICATION_REFUSED_WITH_DATA_INTACT=PASS\n'

start_fixture "$rollback_db"
test "$(sql "$source_db" -Atc 'SELECT system_identifier FROM pg_control_system()')" != \
    "$(sql "$rollback_db" -Atc 'SELECT system_identifier FROM pg_control_system()')"
test "$(sql "$rollback_db" -Atc "SELECT to_regnamespace('schema4') IS NULL")" = t
sql "$rollback_db" <<'SQL'
CREATE ROLE omega_core_service NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE omega_core_readonly NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE omega_existing_writer NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE omega_existing_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
GRANT omega_core_service TO omega_existing_writer;
GRANT omega_core_readonly TO omega_existing_reader;
SQL
test "$(sha256sum < "$work/pre-migration.dump")" = "$backup_digest"
docker exec -i "$rollback_db" pg_restore --exit-on-error --single-transaction -U ci_admin \
    -d omega_migration < "$work/pre-migration.dump"
snapshot "$rollback_db" > "$work/restored-baseline.json"
cmp "$work/baseline.json" "$work/restored-baseline.json"
test "$(sql "$rollback_db" -Atc "SELECT to_regclass('schema4.request_nonces') IS NULL")" = t
sql "$rollback_db" < "$work/schema4-assertions.sql"
test "$(sql "$source_db" -Atc 'SELECT COUNT(*) FROM schema4.request_nonces')" = 1
printf 'PRE_MIGRATION_BACKUP_RESTORED_IN_SEPARATE_CLUSTER=PASS\n'
printf 'OMEGA_LOCAL_SCHEMA4_MIGRATION_REHEARSAL=PASS\n'
