#!/bin/sh
# Database-per-service (requirement 3): one database + one login role per service.
# Each role owns only its database; CONNECT is revoked from PUBLIC so a service
# cannot even open another service's database.
set -eu
for db in $SERVICE_DATABASES; do
  role="${db}_svc"
  echo "creating database $db owned by $role"
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres <<SQL
CREATE ROLE ${role} LOGIN PASSWORD '${SERVICE_DB_PASSWORD}';
CREATE DATABASE ${db} OWNER ${role};
REVOKE CONNECT ON DATABASE ${db} FROM PUBLIC;
GRANT CONNECT ON DATABASE ${db} TO ${role};
SQL
done
