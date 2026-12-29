# Run on your PC: sends a text file to the Workhorse server, drafts from it, brings the drafts back.
#   powershell -ExecutionPolicy Bypass -File .\wh.ps1 .\my-transcript.txt
param(
    [Parameter(Mandatory = $true)][string]$File,
    [string]$Server = "workhorse@187.77.15.161",
    [string]$Key = "$env:USERPROFILE\.ssh\id_ed25519_workhorse",
    [string]$SaveTo = "$env:USERPROFILE\workhorse-drafts"
)
if (-not (Test-Path -LiteralPath $File -PathType Leaf)) { Write-Host "No such file: $File"; exit 1 }
$opts = @("-i", $Key, "-o", "IdentitiesOnly=yes")
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"

& ssh @opts $Server "mkdir -p inbox"
if ($LASTEXITCODE -ne 0) { Write-Host "Could not reach the server."; exit 1 }
& scp @opts $File "${Server}:inbox/$stamp.txt"
if ($LASTEXITCODE -ne 0) { Write-Host "Upload failed."; exit 1 }

Write-Host "Drafting. This can take a few minutes..."
$remote = & ssh @opts $Server "python3 apps/harness2/workhorse/tools/job.py repurpose inbox/$stamp.txt --print-path"
if ($LASTEXITCODE -ne 0) { Write-Host "The job stopped. The reason is above."; exit 1 }

New-Item -ItemType Directory -Force -Path $SaveTo | Out-Null
$local = Join-Path $SaveTo "drafts-$stamp.md"
& scp @opts "${Server}:$remote" $local
if ($LASTEXITCODE -ne 0) { Write-Host "Download failed. The drafts are on the server at $remote"; exit 1 }
Write-Host "Saved: $local"
notepad $local
