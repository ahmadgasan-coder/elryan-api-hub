#!/bin/sh
set -eu

psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  --set ON_ERROR_STOP=1 --set app_password="$APP_DB_PASSWORD" <<'SQL'
CREATE ROLE elryan_app LOGIN PASSWORD :'app_password';
ALTER DATABASE elryan OWNER TO elryan_app;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
SQL
