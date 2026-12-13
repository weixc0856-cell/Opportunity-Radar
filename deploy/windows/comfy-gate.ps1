function Enter-ComfyGate {
  $ErrorActionPreference = 'Stop'
  $path = $env:COMFYUI_PAUSE_LOCK_FILE
  if (!$path) { $path = Join-Path $env:USERPROFILE 'pause_comfyui.lock' }
  [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($path))
  return [IO.File]::Open("$path.gate", 'OpenOrCreate', 'ReadWrite', 'None')
}

function Request-ComfyRelease([switch]$Reuse) {
  $ErrorActionPreference = 'Stop'
  $ports = @(Get-ComfyPorts)
  $busy = $false
  foreach ($port in $ports) {
    $q = Invoke-RestMethod "http://127.0.0.1:$port/queue" -MaximumRedirection 0 -TimeoutSec 5
    if ($q.queue_running -isnot [array] -or $q.queue_pending -isnot [array]) { throw "Invalid queue on $port" }
    if ($q.queue_running.Count -or $q.queue_pending.Count) { $busy = $true }
  }
  if (!$busy) {
    if ($Reuse) { return $true }
    foreach ($port in $ports) {
      $null = Invoke-WebRequest "http://127.0.0.1:$port/free" -UseBasicParsing -Method Post -TimeoutSec 5 -MaximumRedirection 0 -ContentType 'application/json' -Body '{"unload_models":true,"free_memory":true}'
    }
    return $true
  }
  return $false
}

function Get-LocalQwen {
  $listener = Get-NetTCPConnection -LocalPort 8080 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
  if (!$listener) { return }
  $server = Get-Process -Id $listener.OwningProcess -ErrorAction Stop
  if ($server.ProcessName -ne 'llama-server') { throw '8080 is not llama-server' }
  $headers = @{Authorization = "Bearer $(Get-EnvValue 'OR_LLM_API_KEY')"}
  $models = Invoke-RestMethod 'http://127.0.0.1:8080/v1/models' -Headers $headers -MaximumRedirection 0 -TimeoutSec 8 -ErrorAction Stop
  foreach ($id in $models.data.id) {
    if ($id -in 'Qwen4-35B-A3B','qwen4') { return $id }
  }
  throw '8080 does not serve a recognized Qwen4 model'
}

function Get-ComfyPorts {
  [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners() |
      Where-Object { $_.Port -in 8188,8189 } | Select-Object -ExpandProperty Port -Unique
}
