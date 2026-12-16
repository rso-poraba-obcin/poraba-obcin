#!/bin/sh
# 1. Runs DB migrations if RUN_MIGRATIONS=true and the service has Alembic.
#    (On Kubernetes this is done by a pre-install/pre-upgrade Job instead.)
# 2. Starts the given command, or by default the service package: python -m $SERVICE_PACKAGE
set -e
if [ "${RUN_MIGRATIONS:-false}" = "true" ] && [ -f alembic.ini ]; then
    echo "{\"event\": \"migrations.running\", \"service\": \"${SERVICE_NAME:-unknown}\"}"
    alembic upgrade head
fi
if [ "$#" -eq 0 ]; then
    set -- python -m "${SERVICE_PACKAGE:?SERVICE_PACKAGE not set}"
fi
exec "$@"
