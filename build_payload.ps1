$ErrorActionPreference = 'Stop'
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Output = Join-Path $Here 'dist\payload'
if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw 'Python 3.8+ is required.'
}
& python (Join-Path $Here 'run_patcher.py') --build-only $Output
if ($LASTEXITCODE -ne 0) { throw 'Payload build failed.' }
Write-Host "Payload generated: $Output"
