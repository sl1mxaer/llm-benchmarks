$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$dir = 'E:\BenchPilot\Clean9'
$name = 'BenchPilotClean9'
$t = Get-ScheduledTask -TaskName $name -TaskPath '\'
$t.State
if ($t.State -ne 'Running') {
    Get-ScheduledTaskInfo -TaskName $name | Select-Object LastRunTime, LastTaskResult | Format-List
}
foreach ($f in 'status.txt','latest.md') {
    if (Test-Path "$dir\$f") { Get-Content "$dir\$f" -Encoding UTF8 }
}
if (Test-Path "$dir\history.log") { Get-Content "$dir\history.log" -Encoding UTF8 -Tail 6 }
