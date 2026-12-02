param([int]$Port = 8777)
$ErrorActionPreference = 'Stop'
$runtime = Join-Path $PSScriptRoot 'runtime\python\python.exe'
if (-not (Test-Path -LiteralPath $runtime)) { throw 'Bundled Python runtime missing' }
Write-Host "Open http://127.0.0.1:$Port/ to review memory. Keep this window running."
& $runtime -B (Join-Path $PSScriptRoot 'run_review.py') --port $Port
exit $LASTEXITCODE
