# Outage demo (requirement 13): the application keeps working while parts of it are down, and
# catches up by itself when they return.
#
#   powershell -ExecutionPolicy Bypass -File scripts/demo-outage.ps1           # runs through
#   powershell -ExecutionPolicy Bypass -File scripts/demo-outage.ps1 -Pause    # waits for Enter
#
# Runs in its own docker compose project (poraba-demo) with synthetic data. The normal project,
# its data and the real UJP are not touched. Needs the images: docker compose build
#
#   -Keep   leave the demo running afterwards (map: http://localhost:18080)

param([switch]$Pause, [switch]$Keep)

$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot)
$project = '-p', 'poraba-demo', '-f', 'docker-compose.yml', '-f', 'deploy/compose/demo.yml'
$services = 'ui', 'analytics-api', 'processing', 'tzijz-ingest', 'mock-ujp'
$map = 'http://localhost:18080/api/v1/municipalities?year=2024'
$ingest = 'http://localhost:18001/api/v1/fetches'

function Invoke-Compose {
    # docker writes its progress to stderr, which Windows PowerShell would treat as an error.
    $ErrorActionPreference = 'Continue'
    & docker compose @project --progress quiet @args 2>&1 | ForEach-Object { "$_" } | Where-Object { $_ }
    if ($LASTEXITCODE -ne 0) { throw "docker compose $args failed" }
}
function Write-Step($text) {
    if ($Pause) { Read-Host "`nEnter to continue" | Out-Null }
    Write-Host "`n== $text" -ForegroundColor Cyan
}
function Confirm-That($text, [scriptblock]$condition, $seconds = 90) {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while ($true) {
        try { if (& $condition) { break } } catch { }
        if ($timer.Elapsed.TotalSeconds -gt $seconds) { throw "NOT TRUE after $seconds s: $text" }
        Start-Sleep -Milliseconds 500
    }
    Write-Host ("   OK  {0} ({1:0.0} s)" -f $text, $timer.Elapsed.TotalSeconds) -ForegroundColor Green
}
function Get-Months($code) {
    $row = (Invoke-RestMethod $map -TimeoutSec 10) | Where-Object { $_.sifra -eq $code }
    if ($row.totals) { $row.totals.months } else { 0 }
}
function Get-Waiting {
    # Events that `processing` has not finished: not delivered yet, or waiting for a retry.
    $info = Invoke-RestMethod 'http://localhost:18222/jsz?consumers=1' -TimeoutSec 5
    $consumer = $info.account_details.stream_detail.consumer_detail | Where-Object { $_.name -eq 'processing' }
    $consumer.num_pending + $consumer.num_ack_pending
}
function Send-Fetch($code, $period) {
    $body = @{ obcina = $code; period = $period } | ConvertTo-Json
    (Invoke-RestMethod $ingest -Method Post -Body $body -ContentType 'application/json' -TimeoutSec 30).status
}
function Get-Readiness($port) {
    (Invoke-RestMethod "http://localhost:$port/health/ready" -TimeoutSec 5).status
}

try {
    Write-Host 'Starting an isolated copy of the application ...'
    Invoke-Compose up -d @services
    Confirm-That 'all services are ready' {
        (Get-Readiness 18001) -eq 'up' -and (Get-Readiness 18002) -eq 'up' -and (Get-Readiness 18003) -eq 'up'
    } 120

    Write-Step 'Normal operation: Ljubljana, January 2024'
    Confirm-That 'the file is downloaded and announced' { (Send-Fetch '061' '2024-01') -in 'published', 'unchanged' }
    Confirm-That 'the map shows 1 month for Ljubljana' { (Get-Months '061') -eq 1 }

    Write-Step 'Outage 1: processing is down while new files arrive'
    Invoke-Compose stop processing
    Confirm-That 'a new month of Ljubljana is downloaded' { (Send-Fetch '061' '2024-02') -eq 'published' }
    Confirm-That 'a month of Kranj is downloaded' { (Send-Fetch '052' '2024-01') -eq 'published' }
    Confirm-That '2 events wait in NATS' { (Get-Waiting) -eq 2 }
    Confirm-That 'the map still works, with the old data' { (Get-Months '061') -eq 1 }
    Invoke-Compose start processing
    Confirm-That 'after the return the map shows both new months' {
        (Get-Months '061') -eq 2 -and (Get-Months '052') -eq 1
    }
    Confirm-That 'no event is waiting' { (Get-Waiting) -eq 0 }

    Write-Step 'Outage 2: the file storage is down while an event is processed'
    Invoke-Compose stop azurite
    $resend = @{ obcina = '061'; period = '2024-02' } | ConvertTo-Json
    Invoke-RestMethod "$ingest/resend" -Method Post -Body $resend -ContentType 'application/json' | Out-Null
    Confirm-That 'processing fails and the event waits for a retry' {
        (Invoke-RestMethod 'http://localhost:18002/metrics/') -match 'events_consumed_total{.*outcome="failed".*} [1-9]' -and (Get-Waiting) -eq 1
    }
    Confirm-That 'the map still works' { (Get-Months '061') -eq 2 }
    Invoke-Compose start azurite
    Confirm-That 'the event is processed without any action' { (Get-Waiting) -eq 0 } 120

    Write-Step 'Outage 3: NATS is down'
    Invoke-Compose stop nats
    Confirm-That 'the map still works' { (Get-Months '061') -eq 2 }
    Confirm-That 'analytics-api reports degraded, but keeps getting traffic' { (Get-Readiness 18003) -eq 'degraded' }
    Invoke-Compose restart analytics-api
    Confirm-That 'analytics-api even starts without NATS' { (Get-Months '061') -eq 2 }
    Invoke-Compose start nats
    Confirm-That 'both consumers are connected again' {
        (Get-Readiness 18002) -eq 'up' -and (Get-Readiness 18003) -eq 'up'
    }
    Invoke-RestMethod "$ingest/resend" -Method Post -Body $resend -ContentType 'application/json' | Out-Null
    Confirm-That 'new events are processed again' {
        $n = Invoke-RestMethod 'http://localhost:18222/jsz?consumers=1'
        $c = $n.account_details.stream_detail.consumer_detail | Where-Object { $_.name -eq 'analytics' }
        $c.ack_floor.stream_seq -ge 5 -and (Get-Waiting) -eq 0
    }

    Write-Host "`nAll checks passed." -ForegroundColor Green
}
finally {
    if ($Keep) {
        Write-Host 'Still running: http://localhost:18080'
        Write-Host "Remove it with: docker compose $project down -v"
    }
    else {
        Write-Host 'Removing the demo ...'
        Invoke-Compose down -v
    }
}
