param(
  [string]$TaskName = 'OpportunityRadarDaily',
  [string]$ProjectPath = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path,
  [string]$StartTime = '06:00'
)
$ErrorActionPreference = 'Stop'
$scriptPath = Join-Path $ProjectPath 'deploy\windows\run-digest.ps1'
$retryName = $TaskName + 'GpuRetry'
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$scriptPath`" -RetryOnly"
$start = [datetime]::ParseExact($StartTime, 'HH:mm', [cultureinfo]::InvariantCulture)
$triggers = foreach ($minutes in 15,30,60,120,180,240) {
  New-ScheduledTaskTrigger -Daily -At ($start.AddMinutes($minutes))
}
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 300) -DontStopIfGoingOnBatteries -AllowStartIfOnBatteries -MultipleInstances IgnoreNew
$previous = Get-ScheduledTask -TaskName $retryName -ErrorAction SilentlyContinue
if ($previous -and $previous.Actions.Arguments -notlike "*$scriptPath* -RetryOnly") { throw "Task name already used: $retryName" }
Register-ScheduledTask -TaskName $retryName -Action $action -Trigger $triggers -Settings $settings -Description 'Retry only a GPU-deferred local digest from today' -Force | Out-Null
$registeredRetry = Get-ScheduledTask -TaskName $retryName
$registeredRetry.Actions.Arguments
$registeredRetry.Triggers.StartBoundary
