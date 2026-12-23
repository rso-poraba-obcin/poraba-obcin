# Demo of the API gateway (requirement 23): routes, HTTPS, accounts and the rate limit.
#
#   powershell -ExecutionPolicy Bypass -File scripts/demo-gateway.ps1            # local Kubernetes
#   ... -Url https://poraba-obcin.austriaeast.cloudapp.azure.com -AdminPassword ... -ReaderPassword ...
#
# Changes nothing. The defaults are the public local
# passwords from values-dev.yaml.

param(
    [string]$Url = 'https://localhost:8443',
    [string]$HttpUrl = '',
    [string]$AdminPassword = 'local-dev-only',
    [string]$ReaderPassword = 'local-read-only'
)
$ErrorActionPreference = 'Stop'
$isLocal = $Url -like 'https://localhost*'
if (-not $HttpUrl) { $HttpUrl = if ($isLocal) { 'http://localhost:8090' } else { $Url -replace '^https', 'http' } }
$insecure = if ($isLocal) { '-k' } else { '--tlsv1.2' }   # only the local certificate is self-signed
$admin, $reader = "admin:$AdminPassword", "reader:$ReaderPassword"
$script:failed = 0

function Test-Request($text, $expected, [string[]]$curl) {
    $status = & curl.exe -s $insecure -m 20 -o NUL -w '%{http_code}' @curl
    $isOk = $status -eq $expected
    if (-not $isOk) { $script:failed++ }
    $color = if ($isOk) { 'Green' } else { 'Red' }
    Write-Host ('   {0,-4} {1,-58} {2}' -f $(if ($isOk) { 'OK' } else { 'FAIL' }), $text, $status) -ForegroundColor $color
}

Write-Host "`n== One address, several services" -ForegroundColor Cyan
Test-Request 'http:// is redirected to https://' '301' "$HttpUrl/"
Test-Request '/                       -> ui' '200' "$Url/"
Test-Request '/api/v1/years           -> analytics-api' '200' "$Url/api/v1/years"
Test-Request '/api/v1/payments        -> processing' '200' "$Url/api/v1/payments?obcina=061&limit=1"
Test-Request '/monitoring/            -> Grafana' '200' '-L', "$Url/monitoring/"

Write-Host "`n== Admin APIs: who are you, and what may you do" -ForegroundColor Cyan
Test-Request 'no password' '401' "$Url/admin/ingest/config"
Test-Request 'wrong password' '401' '-u', 'admin:wrong', "$Url/admin/ingest/config"
Test-Request 'reader reads' '200' '-u', $reader, "$Url/admin/ingest/config"
Test-Request 'reader opens the API documentation of processing' '200' '-u', $reader, "$Url/admin/processing/docs"
$resend = '-X', 'POST', '-d', 'obcina=061', "$Url/admin/ingest/api/v1/fetches/resend"
Test-Request 'reader may not change anything' '401' (@('-u', $reader) + $resend)
# 422 comes from the service: the gateway let the request through, only its content is invalid.
Test-Request 'admin gets through to the service (invalid content)' '422' (@('-u', $admin) + $resend)

Write-Host "`n== Rate limit: 60 requests at once to the admin API" -ForegroundColor Cyan
$many = & curl.exe -s $insecure -m 20 -Z --parallel-max 30 -o NUL -w '%{http_code}\n' "$Url/admin/ingest/config?[1-60]"
$many | Group-Object | Sort-Object Name | ForEach-Object { Write-Host ('   {0} x {1}' -f $_.Count, $_.Name) }
if (-not ($many -contains '429')) { $script:failed++; Write-Host '   FAIL no request was rejected' -ForegroundColor Red }

if ($script:failed) { throw "$script:failed checks failed" }
Write-Host "`nAll checks passed." -ForegroundColor Green
Write-Host "API documentation: $Url/admin/ingest/docs, /admin/processing/docs, /admin/analytics/docs"
