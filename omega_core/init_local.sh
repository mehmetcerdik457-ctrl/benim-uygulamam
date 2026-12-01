#!/bin/sh
set -eu
export OMEGA_API_PASSWORD="$(cat /run/secrets/api_password)"
test -n "$OMEGA_API_PASSWORD"
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv api_password OMEGA_API_PASSWORD
CREATE ROLE omega_http LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD :'api_password';
GRANT omega_core_service TO omega_http;
SQL
unset OMEGA_API_PASSWORD
