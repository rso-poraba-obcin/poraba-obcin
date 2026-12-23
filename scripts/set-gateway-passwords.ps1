# Creates new random passwords for the accounts `admin` and `reader` of the API gateway, stores
# their hashes in the Secret of the application and prints the passwords once. Needed one time
# before the gateway is installed on AKS; run it again to change the passwords.
#
#   powershell -ExecutionPolicy Bypass -File scripts/set-gateway-passwords.ps1 -Context rso-cluster
#
# Needs Docker (htpasswd runs in a container). Not for local Kubernetes: Helm manages that Secret.

param(
    [Parameter(Mandatory)][string]$Context,
    [string]$Namespace = 'poraba',
    [string]$Secret = 'poraba-secrets'
)
$ErrorActionPreference = 'Stop'

function New-Password {
    $alphabet = 'abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'
    $random = [Security.Cryptography.RandomNumberGenerator]::Create()
    $byte = New-Object byte[] 1
    $password = ''
    while ($password.Length -lt 24) {
        $random.GetBytes($byte)
        # Bytes that would make some characters more likely than others are skipped.
        if ($byte[0] -lt 256 - 256 % $alphabet.Length) { $password += $alphabet[$byte[0] % $alphabet.Length] }
    }
    $password
}
function Get-Account($name, $password) {
    $line = docker run --rm httpd:2.4-alpine htpasswd -nbB $name $password | Where-Object { $_ }
    if ($LASTEXITCODE -ne 0) { throw 'htpasswd failed' }
    $line
}
function ConvertTo-Base64($text) { [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes($text)) }

kubectl --context $Context -n $Namespace get secret $Secret -o name | Out-Null
if ($LASTEXITCODE -ne 0) { throw "secret $Secret not found in $Context/$Namespace (is the cluster running?)" }

$adminPassword, $readerPassword = (New-Password), (New-Password)
$admin = Get-Account 'admin' $adminPassword
$reader = Get-Account 'reader' $readerPassword
$patch = @{ data = @{
        'gateway-admins'  = ConvertTo-Base64 "$admin`n"
        'gateway-readers' = ConvertTo-Base64 "$admin`n$reader`n"
    }
} | ConvertTo-Json

# From a file, because Windows PowerShell removes the quotes from arguments.
$file = New-TemporaryFile
try {
    [IO.File]::WriteAllText($file, $patch)
    kubectl --context $Context -n $Namespace patch secret $Secret --patch-file $file
    if ($LASTEXITCODE -ne 0) { throw 'the secret was not changed' }
}
finally { Remove-Item $file }

if (kubectl --context $Context -n $Namespace get deployment gateway --ignore-not-found -o name) {
    kubectl --context $Context -n $Namespace rollout restart deployment gateway   # reads them at start
}
Write-Host "`nSave these in a password manager, they are not shown again:"
Write-Host "  admin   $adminPassword"
Write-Host "  reader  $readerPassword"
