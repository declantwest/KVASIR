param(
    [Parameter(ValueFromRemainingArguments=$true)]
    [string[]]$MemoryArgs
)
$ErrorActionPreference = 'Stop'
$env:PYTHONDONTWRITEBYTECODE = '1'
$runtime = Join-Path $PSScriptRoot 'runtime\python\python.exe'
if (-not (Test-Path -LiteralPath $runtime)) {
    throw 'Bundled runtime missing. Restore runtime/python inside AI_Data_Memory.'
}
& $runtime -B (Join-Path $PSScriptRoot 'run_memory.py') @MemoryArgs
exit $LASTEXITCODE
