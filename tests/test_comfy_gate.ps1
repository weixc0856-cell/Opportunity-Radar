$ErrorActionPreference = 'Stop'
. "$PSScriptRoot/../deploy/windows/comfy-gate.ps1"
function Get-ComfyPorts { 8188; 8189 }
function Write-RunLog($Message) {}
function Start-Sleep($Seconds) { throw 'unexpected sleep' }
function Invoke-RestMethod($Uri, $MaximumRedirection, $TimeoutSec) {
  $script:probes++
  if (!$Uri.EndsWith('/queue')) { throw 'Unexpected endpoint' }
  if ($Uri -match '8189') { return $script:queue }
  return @{queue_running=@();queue_pending=@()}
}
function Invoke-WebRequest($Uri, [switch]$UseBasicParsing, $Method, $TimeoutSec, $MaximumRedirection, $ContentType, $Body) {
  if (!$Uri.EndsWith('/free') -or $Method -ne 'Post') { throw 'Unexpected mutation' }
  $script:released++
}
$released = 0
$probes = 0
$queue = @{queue_running=@(1);queue_pending=@()}
if (Request-ComfyRelease) { throw 'running queue ignored' }
$queue = @{queue_running=@();queue_pending=@(1)}
if (Request-ComfyRelease) { throw 'pending queue ignored' }
if ($released) { throw 'released busy queue' }
$queue = @{queue_running=@();queue_pending=@()}
if (!(Request-ComfyRelease) -or $released -ne 2) { throw 'expected both ports released' }
if ($probes -ne 6) { throw 'expected one probe per port per invocation' }
if (!(Request-ComfyRelease -Reuse) -or $released -ne 2) { throw 'reuse caused an unload' }
function Get-ComfyPorts {}
if (!(Request-ComfyRelease) -or $probes -ne 8 -or $released -ne 2) { throw 'offline probe' }
function Get-NetTCPConnection($LocalPort,$State,$ErrorAction) { @{OwningProcess=1} }
function Get-Process($Id,$ErrorAction) { @{ProcessName='llama-server'} }
function Get-EnvValue($Key) { 'test' }
function Invoke-RestMethod { @{data=@(@{id=$script:model})} }
foreach ($model in 'qwen4','Qwen4-35B-A3B') {
  if ((Get-LocalQwen) -ne $model) { throw 'wrong alias' }
}
$model='other'
try { Get-LocalQwen; throw 'wrong model accepted' } catch { if ($_ -notmatch 'recognized Qwen4') { throw } }
'Comfy queue and local Qwen checks passed'
