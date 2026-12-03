# Local-only helpers for the signed API's isolated Compose database.

omega_fail() {
    printf '%s\n' "$*" >&2
    exit 1
}

omega_docker() {
    docker --host="unix://$omega_docker_socket" "$@"
}

omega_connect_local() {
    local root="$1"
    local network='omega-local-candidate_isolated'
    local expected labels attached version

    unset DOCKER_CONTEXT DOCKER_HOST DOCKER_TLS DOCKER_TLS_VERIFY DOCKER_CERT_PATH
    omega_docker_socket=/var/run/docker.sock
    if [[ ! -S "$omega_docker_socket" && -n "${XDG_RUNTIME_DIR:-}" ]]; then
        omega_docker_socket="$XDG_RUNTIME_DIR/docker.sock"
    fi
    [[ -S "$omega_docker_socket" ]] || omega_fail "Yerel Docker soketi bulunamadı."

    omega_db="$(omega_docker ps --quiet --no-trunc \
        --filter label=com.docker.compose.project=omega-local-candidate \
        --filter label=com.docker.compose.service=db \
        --filter label=com.docker.compose.oneoff=False)"
    [[ "$omega_db" =~ ^[a-f0-9]{64}$ ]] || omega_fail "İzole OMEGA Compose DB çalışmıyor veya birden fazla aday var."

    expected="$root/omega_core/compose.yml"
    labels="$(omega_docker inspect --format '{{index .Config.Labels "com.docker.compose.project.config_files"}}' "$omega_db")"
    [[ "$labels" == "$expected" ]] || omega_fail "DB bu deponun omega_core/compose.yml dosyasıyla başlatılmalı."
    attached="$(omega_docker inspect --format '{{range $name, $_ := .NetworkSettings.Networks}}{{println $name}}{{end}}' "$omega_db")"
    [[ "$attached" == "$network" ]] \
        && [[ "$(omega_docker network inspect --format '{{.Internal}}' "$network")" == true ]] \
        && [[ "$(omega_docker inspect --format '{{.HostConfig.PublishAllPorts}} {{len .HostConfig.PortBindings}}' "$omega_db")" == 'false 0' ]] \
        || omega_fail "OMEGA DB yalnızca dahili ağa bağlı olmalı ve host'a port açmamalı."

    version="$(omega_psql omega_local -Atc 'SHOW server_version_num')"
    [[ "$version" =~ ^[0-9]{6}$ ]] || omega_fail "PostgreSQL sürümü doğrulanamadı."
    omega_pg_major=$((version / 10000))
}

omega_db_exec() {
    omega_docker exec -i "$omega_db" env PGOPTIONS= PGSERVICEFILE=/dev/null "$@"
}

omega_psql() {
    local database="$1"
    shift
    omega_db_exec psql -X --no-password --host=/var/run/postgresql --port=5432 \
        --username=omega_bootstrap --dbname="$database" --set=ON_ERROR_STOP=1 "$@"
}

omega_validate_dump() {
    local archive="$1"
    local table_of_contents
    cmp -s <(printf PGDMP) <(head -c 5 -- "$archive") || omega_fail "Geçersiz PostgreSQL custom arşivi."
    table_of_contents="$(omega_db_exec pg_restore --list < "$archive")" \
        || omega_fail "PostgreSQL arşiv kataloğu okunamadı."
    awk -v expected="$omega_pg_major" '
        /^;[[:space:]]+Format: CUSTOM$/ { custom = 1 }
        /^;[[:space:]]+dbname: omega_local$/ { source = 1 }
        /^;[[:space:]]+Dumped from database version:/ {
            sub(/^.*version:[[:space:]]+/, "")
            if (match($0, /^[0-9]+/)) major = substr($0, RSTART, RLENGTH)
        }
        /^[0-9]+; [0-9]+ [0-9]+ SCHEMA - schema4 / { schema = 1 }
        /^[0-9]+; [0-9]+ [0-9]+ TABLE DATA schema4 / { data[$7] = 1 }
        END {
            exit !(custom && source && major == expected && schema &&
                data["core_entities"] && data["tombstone_records"] && data["request_nonces"])
        }
    ' <<< "$table_of_contents" || omega_fail "Arşiv omega_local schema4 verisine ve PostgreSQL $omega_pg_major sürüm ailesine uymuyor."
}
