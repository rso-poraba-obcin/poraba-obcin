# Copies the data of the running docker compose stack into the local Kubernetes release
# (Docker Desktop, namespace poraba): rows of every service database and all Azurite blobs.
#
# Both must be running. The copy runs inside the cluster and reads the compose ports on the
# host through host.docker.internal, so no binary data passes through PowerShell.
# Target tables are emptied first, so the script can be run again. Local use only.
#
#   powershell -ExecutionPolicy Bypass -File scripts/copy-compose-to-k8s.ps1

$ErrorActionPreference = 'Stop'
$ns = 'poraba'
$databases = 'tzijz_ingest', 'processing', 'analytics'
$composePassword = if ($env:POSTGRES_PASSWORD) { $env:POSTGRES_PASSWORD } else { 'local-dev-only' }

$context = kubectl config current-context
if ($context -ne 'docker-desktop') { throw "kubectl context is '$context', expected docker-desktop" }

foreach ($db in $databases) {
    Write-Host "== $db"
    # Dump only rows (the schema comes from the migrations), without alembic_version, then empty
    # the target tables and restore in one transaction. Triggers are off so the order of
    # foreign keys does not matter.
    $sh = @"
set -e
PGPASSWORD='$composePassword' pg_dump -h host.docker.internal -p 5432 -U postgres -Fc --data-only --exclude-table=alembic_version -f /tmp/$db.dump $db
tables=`$(psql -U postgres -d $db -Atc "select string_agg(format('%I.%I', schemaname, tablename), ', ') from pg_tables where schemaname = 'public' and tablename <> 'alembic_version'")
psql -U postgres -d $db -v ON_ERROR_STOP=1 -qc "truncate `$tables restart identity cascade"
pg_restore -U postgres -d $db --data-only --disable-triggers --single-transaction /tmp/$db.dump
rm /tmp/$db.dump
psql -U postgres -d $db -qc analyze
psql -U postgres -d $db -Atc "select relname || ': ' || n_live_tup from pg_stat_user_tables where relname <> 'alembic_version' order by 1"
"@
    # As base64: Windows PowerShell 5.1 strips double quotes from native arguments and puts a
    # BOM in front of piped text.
    $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes(($sh -replace "`r", '')))
    kubectl exec -n $ns postgres-0 -- sh -c "echo $b64 | base64 -d | sh"
    if ($LASTEXITCODE -ne 0) { throw "copying $db failed" }
}

Write-Host '== blobs'
Get-Content "$PSScriptRoot/k8s_copy_blobs.py" -Raw |
    kubectl exec -i -n $ns deploy/tzijz-ingest -c tzijz-ingest -- python -
if ($LASTEXITCODE -ne 0) { throw 'copying blobs failed' }

# Services may hold caches or prepared state from the empty database.
kubectl rollout restart deployment -n $ns
kubectl rollout status deployment -n $ns --timeout 3m
Write-Host 'Done: https://localhost:8443'
