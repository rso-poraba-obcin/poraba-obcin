# Applies the current rules of `processing` to old months again, on the cluster you name. Needed
# after a change in classification.py or parsing.py. No data is copied: the service reads the raw
# files that the cluster already has, and its events also bring analytics-api and reference-ingest
# up to date. UJP is not asked. The site keeps working meanwhile.
#
#   powershell -ExecutionPolicy Bypass -File scripts/reprocess.ps1 -Context rso-cluster
#   ... -Account SI56011007777000059      only months with payments to this account
#   ... -Years 2024,2025                  only these years, e.g. to go on after an interruption
#
# Everything takes about an hour on a laptop. If a rule is about one account, -Account gives the
# same result in a minute, because the other months cannot change.
# On AKS first install the new version (merge to main). Safe to run again at any time.

param(
    [Parameter(Mandatory)][string]$Context,
    [string]$Namespace = 'poraba',
    [string]$Account,
    [string[]]$Years
)
$ErrorActionPreference = 'Stop'
$target = '--context', $Context, '-n', $Namespace

# As base64: Windows PowerShell 5.1 strips double quotes from native arguments.
function Invoke-Pod($pod, $interpreter, $text) {
    $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes(($text -replace "`r", '')))
    kubectl @target exec @pod -- sh -c "echo $b64 | base64 -d | $interpreter"
    if ($LASTEXITCODE -ne 0) { throw "failed in $($pod[0]) (see above)" }
}
function Get-Totals($database, $sql) {
    Invoke-Pod @('postgres-0', '-c', 'postgres') "psql -U postgres -d $database -v ON_ERROR_STOP=1 -At" $sql
}

$processing = 'deploy/processing', '-c', 'processing'
Invoke-Pod $processing 'python -' @'
try:
    from processing.classification import TREASURY_ACCOUNT
except ImportError:
    raise SystemExit("This cluster still runs the old version of processing. Install the new one first.")
'@

$Years = @($Years -split ',' | Where-Object { $_ })  # -File passes "2024,2025" as one text
if (-not $Years) {
    $Years = Get-Totals 'analytics' 'select distinct year from month_summary order by 1;'
}
if ($Years -notmatch '^\d{4}$') { throw 'years look like 2024,2025' }

if ($Account) {
    if ($Account -notmatch '^[A-Z]{2}\d+$') { throw 'an account looks like SI56011007777000059, without spaces' }
    $jobs = Get-Totals 'processing' @"
select json_build_object('obcina', obcina, 'period_prefix', period)
from payments
where replace(account, ' ', '') = '$Account' and left(period, 4) in ('$($Years -join "','")')
group by obcina, period order by period, obcina;
"@
    if (-not $jobs) { throw "nobody was paid on $Account" }
} else {
    # One job per year: if the pod restarts, only that year has to be done again.
    $jobs = $Years | ForEach-Object { "{`"period_prefix`": `"$_`"}" }
}

Invoke-Pod $processing 'python -u -' @"
import json, time, urllib.error, urllib.request

URL = 'http://localhost:8000/api/v1/admin/reprocess'
JOBS = [json.loads(line) for line in '''$($jobs -join "`n")'''.splitlines()]

def call(url, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data, {'Content-Type': 'application/json'})
    return json.load(urllib.request.urlopen(request, timeout=30))

shown = time.monotonic()
def progress(text):  # also keeps the connection open
    global shown
    if time.monotonic() - shown > 20:
        shown = time.monotonic()
        print('  ', text)

def wait(job):
    pause = 0.05
    while job['state'] == 'running':
        time.sleep(pause)
        pause = min(2, pause * 1.5)
        job = call(f"{URL}/{job['id']}")
        progress(f"{job['period_prefix']}: {job['done']} of {job['total']} months")
    return job

def run(body):
    while True:
        try:
            return wait(call(URL, body))
        except urllib.error.HTTPError as error:
            if error.code != 409:
                raise
            progress('waiting for a job that somebody else started')
            for job in call(URL):
                wait(job)

started, done, failed = time.monotonic(), 0, []
for number, body in enumerate(JOBS, 1):
    job = run(body)
    done += job['done']
    failed += job['errors']
    if job['state'] != 'finished':
        raise SystemExit(f'stopped at {body}: {job["errors"]}')
    progress(f'{number} of {len(JOBS)} jobs')
print(f'{done} months again, {len(failed)} failed, {time.monotonic() - started:.0f} s')
for error in failed[:10]:
    print('  ', error)
raise SystemExit(1 if failed else 0)
"@

# The events are applied in the background, so wait until both databases say the same.
Write-Host 'Comparing payments with analytics ...'
$list = $Years -join ','
$payments = Get-Totals 'processing' @"
select left(period, 4) || ' ' || sum(amount) filter (where category = 'spending') || ' ' || sum(amount)
from payments where left(period, 4)::int in ($list) group by left(period, 4) order by 1;
"@
$deadline = (Get-Date).AddMinutes(15)
while ($true) {
    $analytics = Get-Totals 'analytics' @"
select year || ' ' || sum(spending) || ' ' || sum(gross)
from month_summary where year in ($list) group by year order by 1;
"@
    if (-not (Compare-Object @($payments) @($analytics))) { break }
    if ((Get-Date) -gt $deadline) {
        Compare-Object @($payments) @($analytics) | Out-Host
        throw 'analytics still differs from the payments (<= payments, => analytics)'
    }
    Start-Sleep -Seconds 5
}
Write-Host 'Done, analytics has the same totals as the payments (year, spending, all payments):'
$analytics
