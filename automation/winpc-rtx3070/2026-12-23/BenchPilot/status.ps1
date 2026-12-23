$ErrorActionPreference = 'Stop'
(Get-ScheduledTask -TaskName BenchPilotLocal).State
foreach ($file in 'status.txt','latest.md') {
    $path = Join-Path $PSScriptRoot $file
    if (Test-Path -LiteralPath $path) { Get-Content -LiteralPath $path -Encoding UTF8 }
}
