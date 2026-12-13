param(
  [string]$ModelPath = "D:\AI\models\Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf",
  [string]$ServerExe = "D:\AI\bin\llama-server.exe",
  [int]$Port = 8080,
  [string]$Device = "Vulkan0",
  [string]$Alias = "qwen4",
  # Adaptive GPU/CPU mode (2026-12-12):
  #   - auto (default): uses Vulkan GPU-MoE (-ngl 99, ~15 tok/s) when ComfyUI (8188/8189)
  #     is NOT listening AND Vulkan0 reports >= 5500 MiB free VRAM; otherwise automatically
  #     falls back to CPU-only (-ngl 0, ~8.8 tok/s, 0 VRAM) so ComfyUI never OOMs.
  #   - gpu / cpu: force mode explicitly; passing -GpuLayers >= 0 also overrides.
  [ValidateSet('auto','gpu','cpu','coordinated')]
  [string]$DeviceMode = "auto",
  [int[]]$ComfyPorts = @(8188, 8189),
  [int]$MinFreeVramMiB = 5500,
  [int]$ContextSize = 65536,
  [int]$BatchSize = 0,
  [int]$UBatchSize = 0,
  [int]$GpuLayers = -1,
  [int]$CpuMoeLayers = 0,
  [int]$Threads = 8,
  [int]$ThreadsBatch = 16,
  [string]$ApiKey = "",
  [int]$TimeoutSeconds = 600,
  # Single-port policy: the project owns 8080 while it runs. This launcher waits for the
  # project to release the port instead of starting a second LLM server on another port.
  # The wait is capped well under the daily task's 300-minute ExecutionTimeLimit: an 8-hour
  # wait (the old 28800) could never complete, it only made the task look hung and then get
  # killed with no ending line in the log. Giving up at 70 minutes exits 75, which the
  # launcher records as "deferred port 8080" instead of a silent day.
  [int]$MaxWaitSeconds = 4200,
  [int]$PollSeconds = 30,
  [switch]$Foreground
)
$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
if (-not (Test-Path $ServerExe)) { throw "llama-server not found: $ServerExe" }
if (-not (Test-Path $ModelPath)) { throw "Model not found: $ModelPath" }

# The API key lives in .env so the client and server cannot drift apart.
if (-not $ApiKey) {
  $envFile = Join-Path $ProjectRoot ".env"
  if (Test-Path $envFile) {
    foreach ($line in Get-Content $envFile -Encoding UTF8) {
      if ($line -match '^OR_LLM_API_KEY=(.*)$') { $ApiKey = $matches[1].Trim().Trim('"').Trim("'"); break }
    }
  }
}
if (-not $ApiKey -or $ApiKey -like 'replace_*') { throw "No local LLM API key. Set OR_LLM_API_KEY in .env or pass -ApiKey." }

$logDir = Join-Path $ProjectRoot "reports"
New-Item -ItemType Directory -Force $logDir | Out-Null
$pidFile = Join-Path $logDir "llama-server.pid"
$deferLog = Join-Path $logDir "model-defer.log"

function Write-Defer([string]$Message) {
  $utf8 = New-Object System.Text.UTF8Encoding($false)
  [IO.File]::AppendAllText($deferLog, "[$(Get-Date -Format o)] $Message`r`n", $utf8)
  Write-Host $Message
}

function Test-Health {
  try { $r = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 2; return ($r.status -eq 'ok') }
  catch { return $false }
}

function Get-ListenerPid {
  $c = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
       Select-Object -First 1
  if ($c) { return [int]$c.OwningProcess }
  return 0
}

function Get-CmdLine([int]$procId) {
  if ($procId -le 0) { return "" }
  $p = Get-CimInstance Win32_Process -Filter "ProcessId=$procId" -ErrorAction SilentlyContinue
  if ($p) { return [string]$p.CommandLine }
  return ""
}

function Test-OwnServer([string]$cmd) {
  if (-not $cmd) { return $false }
  return ($cmd -like "*--api-key*") -and ($cmd -like "*$ModelPath*")
}

function Get-Inflight {
  try {
    $m = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/metrics" -UseBasicParsing -TimeoutSec 2
    $p = [regex]::Match([string]$m.Content, '(?m)^llamacpp:requests_processing\s+(\d+)')
    $q = [regex]::Match([string]$m.Content, '(?m)^llamacpp:requests_deferred\s+(\d+)')
    if ($p.Success) {
      $d = '0'; if ($q.Success) { $d = $q.Groups[1].Value }
      return "$($p.Groups[1].Value) processing / $d deferred"
    }
    return "metrics unavailable"
  } catch { return "metrics unavailable" }
}

$listener = Get-ListenerPid
if ($listener -gt 0) {
  $cmd = Get-CmdLine $listener
  if (Test-OwnServer $cmd) {
    # Reuse, but do not claim ownership: the launcher that started this server stops it.
    # Writing the pid file here would make run-digest.ps1 stop a server it did not start.
    Write-Host "llama-server is already healthy on port $Port (pid $listener); not owned by this run"
    exit 0
  }
  # A foreign llm-server (normally the project instance) owns the port. Wait for it to finish
  # and stop, rather than opening a second port or killing someone else's process.
  Write-Defer "port $Port is held by pid $listener; deferring digest run."
  $waited = 0
  while ($waited -lt $MaxWaitSeconds) {
    Start-Sleep -Seconds $PollSeconds
    $waited += $PollSeconds
    $listener = Get-ListenerPid
    if ($listener -le 0) {
      Write-Defer "port $Port released after ${waited}s; starting the task server"
      break
    }
    Write-Defer "still waiting (${waited}s): pid $listener, inflight $(Get-Inflight)"
  }
  if ((Get-ListenerPid) -gt 0) {
    Write-Defer "gave up after ${waited}s; port $Port is still held. This run is deferred."
    Write-Host "port $Port still occupied after $MaxWaitSeconds s; nothing was started"
    exit 75
  }
} elseif (Test-Health) {
  Write-Host "llama-server is healthy on port $Port but has no resolvable listener; reusing it"
  exit 0
}

if (-not $Alias) {
  $Alias = [System.IO.Path]::GetFileNameWithoutExtension($ModelPath)
}
$outLog = Join-Path $logDir "llama-server.log"
$errLog = Join-Path $logDir "llama-server.err.log"

function Get-VulkanFreeVramMiB([string]$ExePath, [string]$DevName) {
  try {
    $lines = & $ExePath --list-devices 2>&1
    foreach ($line in $lines) {
      $text = [string]$line
      if ($text -match ([regex]::Escape($DevName) + ':.*?\(\d+\s*MiB,\s*(\d+)\s*MiB\s+free\)')) {
        return [int]$matches[1]
      }
    }
  } catch { }
  return -1
}

function Resolve-EffectiveGpuLayers {
  if ($GpuLayers -ge 0) {
    Write-Host "Device mode: explicit -GpuLayers $GpuLayers"
    return $GpuLayers
  }
  if ($DeviceMode -eq 'cpu') {
    Write-Host "Device mode: forced CPU-only (-ngl 0)"
    return 0
  }
  if ($DeviceMode -eq 'gpu') {
    Write-Host "Device mode: forced Vulkan GPU-MoE (-ngl 99)"
    return 99
  }
  if ($DeviceMode -eq 'coordinated') {
    $freeMiB = Get-VulkanFreeVramMiB -ExePath $ServerExe -DevName $Device
    if ($freeMiB -lt $MinFreeVramMiB) {
      Write-Defer "GPU memory unavailable ($freeMiB MiB free); deferring local digest"
      exit 75
    }
    Write-Host "Coordinated GPU-MoE on $Device ($freeMiB MiB free)"
    return 99
  }
  $comfyBusy = Get-NetTCPConnection -LocalPort $ComfyPorts -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($comfyBusy) {
    Write-Host "Device mode [auto]: ComfyUI port $($comfyBusy.LocalPort) is active (pid $($comfyBusy.OwningProcess)); falling back to CPU-only (-ngl 0)"
    return 0
  }
  $freeMiB = Get-VulkanFreeVramMiB -ExePath $ServerExe -DevName $Device
  if ($freeMiB -ge $MinFreeVramMiB) {
    Write-Host "Device mode [auto]: ComfyUI idle and $Device has ${freeMiB} MiB free (>= ${MinFreeVramMiB} MiB); using Vulkan GPU-MoE (-ngl 99)"
    return 99
  }
  Write-Host "Device mode [auto]: $Device free VRAM is ${freeMiB} MiB (< ${MinFreeVramMiB} MiB); falling back to CPU-only (-ngl 0)"
  return 0
}

$EffectiveGpuLayers = Resolve-EffectiveGpuLayers
$EffectiveBatch = if ($BatchSize -gt 0) { $BatchSize } elseif ($EffectiveGpuLayers -gt 0) { 512 } else { 256 }
$EffectiveUBatch = if ($UBatchSize -gt 0) { $UBatchSize } elseif ($EffectiveGpuLayers -gt 0) { 256 } else { 128 }

# Adaptive Qwen4-35B-A3B launch (2026-12-12):
#   - 64K context, -t 8 -tb 16 (aligned to i7-13700K 8 P-cores), --lazy-mode on (saves
#     11.5 GB RAM + 5-15s fast load), --cache-idle-slots (reuses V10 system prompt across
#     all sequential articles: ~95% prompt cache hit).
#   - GPU-MoE path offloads experts + Engram table to CPU RAM and quantises KV to q8_0.
#   - CORS is limited to the local server itself; the API key is required for every request.
$serverArgs = @(
  '-m', $ModelPath,
  '--host', '127.0.0.1',
  '--port', "$Port",
  '-ngl', "$EffectiveGpuLayers",
  '-c', "$ContextSize",
  '--parallel', '1',
  '-b', "$EffectiveBatch",
  '-ub', "$EffectiveUBatch",
  '-t', "$Threads",
  '-tb', "$ThreadsBatch",
  '-fa', 'on',
  '--lazy-mode', 'on',
  '--cache-idle-slots',
  '--metrics',
  '--jinja',
  '--reasoning', 'off',
  '--alias', "$Alias,Qwen4-35B-A3B,default",
  '--api-key', $ApiKey,
  '--cors-origins', "http://127.0.0.1:$Port,http://localhost:$Port"
)
if ($EffectiveGpuLayers -gt 0) {
  $serverArgs += @('-dev', $Device, '--cpu-moe', '-ot', 'per_layer_token_embd=CPU', '-ctk', 'q8_0', '-ctv', 'q8_0')
}
if ($CpuMoeLayers -gt 0) { $serverArgs += @('--n-cpu-moe', "$CpuMoeLayers") }

if ($Foreground) {
  # Native stderr becomes a terminating NativeCommandError under -Stop on PowerShell 5.1.
  $ErrorActionPreference = "Continue"
  & $ServerExe @serverArgs
  exit $LASTEXITCODE
}

# Redirect the native streams directly: PowerShell does not wrap them into error records,
# so the log shows llama.cpp output instead of "NativeCommandError".
$proc = Start-Process -FilePath $ServerExe -ArgumentList $serverArgs -NoNewWindow -PassThru `
  -RedirectStandardOutput $outLog -RedirectStandardError $errLog
Set-Content -Path $pidFile -Value $proc.Id -Encoding ASCII

for ($i = 0; $i -lt $TimeoutSeconds; $i++) {
  Start-Sleep -Seconds 1
  if ($proc.HasExited) {
    Write-Host "llama-server exited with code $($proc.ExitCode)"
    Remove-Item -Path $pidFile -Force -ErrorAction SilentlyContinue
    if (Test-Path $errLog) { Get-Content $errLog -Tail 20 }
    exit 1
  }
  if (Test-Health) {
    Write-Host "llama-server ready on http://127.0.0.1:$Port (pid $($proc.Id))"
    Write-Host "logs: $outLog ; $errLog"
    exit 0
  }
}
Write-Host "llama-server did not become healthy within $TimeoutSeconds s (pid $($proc.Id))"
if (Test-Path $errLog) { Get-Content $errLog -Tail 20 }
exit 1
