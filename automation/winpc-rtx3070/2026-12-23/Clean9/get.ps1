$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$dir = 'E:\BenchPilot\Clean9'
if ((Get-ScheduledTask -TaskName BenchPilotClean9).State -ne 'Ready') { throw 'Check status first' }
if ((Get-Content "$dir\status.txt" -Raw) -notmatch ' (DONE|INCOMPLETE) ') { throw 'No completed archive for current run' }
[Console]::WriteLine([Convert]::ToBase64String([IO.File]::ReadAllBytes("$dir\clean9-results.zip")))
