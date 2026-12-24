#!/bin/sh
# Database-per-service (requirement 3): one database + one login role per service.
# Each role owns only its database; CONNECT is revoked from PUBLIC so a service
# cannot even open another service's database.
# Databases that exist are left alone, so the script can also add one later.
set -eu
for db in $SERVICE_DATABASES; do
  role="${db}_svc"
  found=$(psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres -Atc \
    "SELECT 1 FROM pg_database WHERE datname = '$db'")
  if [ "$found" = 1 ]; then
    echo "database $db exists"
    continue
  fi
  echo "creating database $db owned by $role"
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres <<SQL
SELECT 'CREATE ROLE ${role} LOGIN' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '${role}')\gexec
ALTER ROLE ${role} PASSWORD '${SERVICE_DB_PASSWORD}';
CREATE DATABASE ${db} OWNER ${role};
REVOKE CONNECT ON DATABASE ${db} FROM PUBLIC;
GRANT CONNECT ON DATABASE ${db} TO ${role};
SQL
done
