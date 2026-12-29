# Run on your PC. Ask your VPS maintainer anything, in plain words. Read-only: nothing on the server is changed.
#   powershell -ExecutionPolicy Bypass -File .\vps.ps1 "is the server healthy?"
param(
    [Parameter(Mandatory = $true, ValueFromRemainingArguments = $true)][string[]]$Request,
    [string]$Provider = $(if ($env:WORKHORSE_PROVIDER) { $env:WORKHORSE_PROVIDER } else { "cli-live" }),
    [string]$SaveTo = "$env:USERPROFILE\workhorse-vps-run\reports"
)
$root = Split-Path -Parent $PSScriptRoot
$env:WORKHORSE_PROVIDER = $Provider
Write-Host "Checking the server (read-only). This can take a minute or two..."
$path = & python (Join-Path $root "tools\vps.py") ask ($Request -join " ") --print-path
if ($LASTEXITCODE -ne 0) { Write-Host "The check stopped. The reason is above."; exit 1 }
New-Item -ItemType Directory -Force -Path $SaveTo | Out-Null
$local = Join-Path $SaveTo ("report-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".md")
Copy-Item -LiteralPath $path -Destination $local
Get-Content -LiteralPath $local -Raw
Write-Host "`nSaved: $local"
