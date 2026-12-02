param([string]$ShortcutDirectory = [Environment]::GetFolderPath('Desktop'))
$ErrorActionPreference = 'Stop'
$runtime = Join-Path $PSScriptRoot 'runtime\python\pythonw.exe'
if (-not (Test-Path -LiteralPath $runtime)) { throw 'Bundled pythonw.exe not found' }
$desktop = $ShortcutDirectory
$shortcutPath = Join-Path $desktop 'K.V.A.S.I.R.lnk'
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $runtime
$shortcut.Arguments = '-B "' + (Join-Path $PSScriptRoot 'launch_kvasir.py') + '" --ask'
$shortcut.WorkingDirectory = $PSScriptRoot
$shortcut.IconLocation = (Join-Path $PSScriptRoot 'explorer\kvasir.ico') + ',0'
$shortcut.Description = 'K.V.A.S.I.R — local answers'
$shortcut.WindowStyle = 1
$shortcut.Save()
$check = $shell.CreateShortcut($shortcutPath)
if ($check.TargetPath -ne $runtime -or
    $check.Arguments -ne ('-B "' + (Join-Path $PSScriptRoot 'launch_kvasir.py') + '" --ask') -or
    $check.WorkingDirectory -ne $PSScriptRoot -or
    $check.IconLocation -ne ((Join-Path $PSScriptRoot 'explorer\kvasir.ico') + ',0') -or
    $check.WindowStyle -ne 1) { throw 'Saved shortcut failed read-back verification' }
[PSCustomObject]@{Shortcut=$shortcutPath; Target=$check.TargetPath; Arguments=$check.Arguments; Icon=$check.IconLocation; Exists=(Test-Path -LiteralPath $shortcutPath)}
