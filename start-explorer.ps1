param([int]$Port = 8776)
$ErrorActionPreference = 'Stop'
$runtime = Join-Path $PSScriptRoot 'runtime\python\python.exe'
if (-not (Test-Path -LiteralPath $runtime)) { throw 'Bundled Python runtime missing' }
Write-Host "Open http://127.0.0.1:$Port in your browser. Press Ctrl+C to stop."
& $runtime -B (Join-Path $PSScriptRoot 'run_explorer.py') --port $Port
