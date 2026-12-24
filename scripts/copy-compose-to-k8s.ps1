# Copies the data of the running docker compose stack into the local Kubernetes release
# (Docker Desktop, namespace poraba): rows of every service database and all Azurite blobs.
#
# Both must be running. The copy runs inside the cluster and reads the compose ports on the
# host through host.docker.internal, so no binary data passes through PowerShell.
# Target tables are emptied first, so the script can be run again. Local use only: every command
# names the docker-desktop context, so AKS is safe even when it is the current context.
#
#   powershell -ExecutionPolicy Bypass -File scripts/copy-compose-to-k8s.ps1
#   ... -Databases processing      only this database (and the blobs that are missing)

param([string[]]$Databases = @('tzijz_ingest', 'processing', 'analytics'))

$ErrorActionPreference = 'Stop'
$target = '--context', 'docker-desktop', '-n', 'poraba'
$composePassword = if ($env:POSTGRES_PASSWORD) { $env:POSTGRES_PASSWORD } else { 'local-dev-only' }

# Runs a script in a pod, in the background. As base64: Windows PowerShell 5.1 strips double
# quotes from native arguments and puts a BOM in front of piped text.
function Start-Copy($name, $pod, $interpreter, $text) {
    $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes(($text -replace "`r", '')))
    Start-Job -Name $name -ArgumentList $target, $pod, "echo $b64 | base64 -d | $interpreter 2>&1" -ScriptBlock {
        param($target, $pod, $command)
        kubectl @target exec @pod -- sh -c $command
        if ($LASTEXITCODE -ne 0) { throw 'copy failed' }
    }
}

function Wait-Copy($jobs) {
    $jobs | Wait-Job | Out-Null
    foreach ($job in $jobs) {
        Write-Host "== $($job.Name) ($([int]($job.PSEndTime - $job.PSBeginTime).TotalSeconds) s)"
        Receive-Job $job -ErrorAction Continue
    }
    $failed = @($jobs | Where-Object { $_.State -ne 'Completed' } | ForEach-Object { $_.Name })
    if ($failed) { throw "copying failed: $($failed -join ', ')" }
}

$jobs = foreach ($db in $Databases) {
    # Dump only rows (the schema comes from the migrations), without alembic_version, then empty
    # the target tables and restore in one transaction. Triggers are off so the order of
    # foreign keys does not matter. Docker Desktop sometimes drops a long connection to the host,
    # so the dump is tried again; the target is not touched before it is complete.
    $sh = @"
set -e
dump() { PGPASSWORD='$composePassword' pg_dump -h host.docker.internal -p 5432 -U postgres -Fc --data-only --exclude-table=alembic_version -f /tmp/$db.dump $db; }
dump || { sleep 5; dump; } || { sleep 15; dump; }
tables=`$(psql -U postgres -d $db -Atc "select string_agg(format('%I.%I', schemaname, tablename), ', ') from pg_tables where schemaname = 'public' and tablename <> 'alembic_version'")
psql -U postgres -d $db -v ON_ERROR_STOP=1 -qc "truncate `$tables restart identity cascade"
pg_restore -U postgres -d $db --data-only --disable-triggers --single-transaction /tmp/$db.dump
rm /tmp/$db.dump
psql -U postgres -d $db -qc analyze
psql -U postgres -d $db -Atc "select relname || ': ' || n_live_tup from pg_stat_user_tables where relname <> 'alembic_version' order by 1"
"@
    Start-Copy $db @('postgres-0') 'sh' $sh
}
Write-Host 'Copying the databases, this takes a few minutes ...'
Wait-Copy $jobs

Write-Host 'Copying the blobs that are missing ...'
$blobs = Get-Content "$PSScriptRoot/k8s_copy_blobs.py" -Raw
Wait-Copy @(Start-Copy 'blobs' @('deploy/tzijz-ingest', '-c', 'tzijz-ingest') 'python -' $blobs)

# Services may hold caches or prepared state from the empty database.
kubectl @target rollout restart deployment
kubectl @target rollout status deployment --timeout 3m
Write-Host 'Done: https://localhost:8443'
