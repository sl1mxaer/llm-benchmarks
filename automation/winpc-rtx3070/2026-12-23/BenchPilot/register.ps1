$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$py = (& python -c "import sys; assert sys.version_info >= (3,11); print(sys.executable)")
if ($LASTEXITCODE -ne 0 -or -not $py) { throw 'Python 3.11+ required' }
if (-not (Test-Path -LiteralPath "$root\bin\llama-server.exe")) { throw 'Missing bin\llama-server.exe' }
$name = 'BenchPilotLocal'
if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) { throw 'Task already exists. Check its path before reusing.' }
$who = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$user = New-ScheduledTaskPrincipal -UserId $who -LogonType Interactive -RunLevel Limited
$action = New-ScheduledTaskAction -Execute $py -Argument ('-X utf8 "' + $root + '\pilot.py"') -WorkingDirectory $root
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 12)
Register-ScheduledTask -TaskName $name -Action $action -Settings $settings -Principal $user -Description 'On-demand local GGUF smoke test'
