$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$root = 'E:\BenchPilot'
$dir = "$root\Clean9"
$name = 'BenchPilotClean9'
$old = Get-ScheduledTask -TaskName 'BenchPilotLocal' -TaskPath '\'
$py = $old.Actions[0].Execute
if ($old.State -eq 'Running') { throw 'BenchPilotLocal still running' }
if (!(Test-Path -LiteralPath $py -PathType Leaf)) { throw 'Cannot find registered Python' }
foreach ($f in 'llama-cli.exe','llama-bench.exe') {
    if (!(Test-Path -LiteralPath "$root\bin\$f" -PathType Leaf)) { throw "Missing $root\bin\$f" }
}
$who = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
if ($old.Principal.UserId -ne $who -and $old.Principal.UserId -ne $env:USERNAME -and $old.Principal.UserId -ne [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value) { throw 'Use the same account as BenchPilotLocal' }
$t = Get-ScheduledTask -TaskName $name -TaskPath '\' -ErrorAction SilentlyContinue
$arg = '-X utf8 -B "E:\BenchPilot\Clean9\clean9.py"'
if ($t) {
    if ($t.State -ne 'Ready') { throw "Task is $($t.State). Check status." }
    if (@($t.Actions).Count -ne 1 -or $t.Actions[0].Execute -ne $py -or $t.Actions[0].Arguments -ne $arg) { throw 'Existing task differs' }
}
$files = [Console]::In.ReadToEnd() | ConvertFrom-Json
[IO.Directory]::CreateDirectory($dir) | Out-Null
foreach ($f in 'clean9.py','system_prompt.txt','cases.json','rubric.md') {
    $data = [Convert]::FromBase64String($files.$f)
    if ($data.Length -lt 100) { throw "Missing $f" }
    $path = "$dir\$f"
    if (Test-Path -LiteralPath $path) {
        if ([Convert]::ToBase64String([IO.File]::ReadAllBytes($path)) -cne $files.$f) { throw "Different existing $path" }
    } else {
        [IO.File]::WriteAllBytes($path,$data)
    }
}
if (!$t) {
    $act = New-ScheduledTaskAction -Execute $py -Argument $arg -WorkingDirectory $dir
    $user = New-ScheduledTaskPrincipal -UserId $who -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 12)
    Register-ScheduledTask -TaskName $name -Action $act -Principal $user -Settings $settings | Out-Null
}
Start-ScheduledTask -TaskName $name
Start-Sleep -Seconds 2
(Get-ScheduledTask -TaskName $name).State
if (Test-Path "$dir\status.txt") { Get-Content "$dir\status.txt" -Encoding UTF8 }
