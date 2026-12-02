param(
    [string]$Python = (Join-Path $PSScriptRoot 'runtime\python\python.exe')
)
$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$buildRoot = Join-Path $projectRoot '.build'
New-Item -ItemType Directory -Force -Path $buildRoot,(Join-Path $buildRoot 'temp'),(Join-Path $buildRoot 'zig-global'),(Join-Path $buildRoot 'zig-local') | Out-Null
$savedEnvironment = @{}
foreach ($key in @('TEMP','TMP','PYTHONPATH','PYTHONDONTWRITEBYTECODE','ZIG_GLOBAL_CACHE_DIR','ZIG_LOCAL_CACHE_DIR')) {
    $savedEnvironment[$key] = [Environment]::GetEnvironmentVariable($key)
}
try {
    $env:TEMP = Join-Path $buildRoot 'temp'
    $env:TMP = $env:TEMP
    $env:PYTHONPATH = Join-Path $buildRoot 'deps'
    $env:PYTHONDONTWRITEBYTECODE = '1'
    $env:ZIG_GLOBAL_CACHE_DIR = Join-Path $buildRoot 'zig-global'
    $env:ZIG_LOCAL_CACHE_DIR = Join-Path $buildRoot 'zig-local'
    $zig = Join-Path $buildRoot 'deps\ziglang\zig.exe'
    if (-not (Test-Path -LiteralPath $zig)) { throw 'Install Cython and ziglang into .build/deps first; see docs/compilation.md.' }
    $cOutput = Join-Path $buildRoot '_textops.c'
    & $Python -B -m cython (Join-Path $projectRoot 'ai_data_memory\_textops.pyx') -o $cOutput
    if ($LASTEXITCODE -ne 0) { throw 'Cython generation failed' }
    $pythonRoot = Split-Path -Parent $Python
    $suffix = & $Python -B -c 'import sysconfig; print(sysconfig.get_config_var("EXT_SUFFIX"))'
    $library = & $Python -B -c 'import sys; print("python%d%d.lib" % sys.version_info[:2])'
    $output = Join-Path $projectRoot ('ai_data_memory\_textops' + $suffix)
    & $zig cc -shared -O3 -DNDEBUG -DMS_WIN64 -I (Join-Path $pythonRoot 'include') $cOutput (Join-Path $pythonRoot ('libs\' + $library)) -o $output
    if ($LASTEXITCODE -ne 0) { throw 'Native compilation failed' }
    $debugSymbols = [IO.Path]::ChangeExtension($output, '.pdb')
    if (Test-Path -LiteralPath $debugSymbols) { Remove-Item -LiteralPath $debugSymbols -Force }
    Write-Output ('Compiled: ' + $output)
} finally {
    foreach ($key in $savedEnvironment.Keys) { [Environment]::SetEnvironmentVariable($key,$savedEnvironment[$key]) }
}
