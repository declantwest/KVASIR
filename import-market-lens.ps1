$ErrorActionPreference = 'Stop'
$runtime = Join-Path $PSScriptRoot 'runtime/python/python.exe'
Push-Location $PSScriptRoot
try {
    & $runtime -B -m ai_data_memory.market_import @args
    if ($LASTEXITCODE -ne 0) { throw 'Market Lens import failed; inspect the import ledger and manifests.' }
} finally {
    Pop-Location
}
