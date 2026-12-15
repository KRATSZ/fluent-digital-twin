param(
  [Parameter(Mandatory=$true)][string]$MethodName,
  [ValidateSet('sim','real')][string]$Mode = 'sim',
  [Parameter(Mandatory=$true)][string]$EvidencePath,
  [string]$WorklistPath = '',
  [int]$TimeoutSec = 300
)
$ErrorActionPreference = 'Continue'
if (-not (Test-Path (Split-Path -Parent $EvidencePath))) {
  New-Item -ItemType Directory -Force -Path (Split-Path -Parent $EvidencePath) | Out-Null
}
$script:modeText = $null
$script:states = @()
$script:dialogs = @()
$script:vx = @()
$script:lastState = $null
$script:runClicked = $false
$script:runFinished = $false
$script:runFinishedWithWarnings = $false
$script:finalState = $null
$script:auditFile = $null
$script:auditLines = @()
$script:prepLog = Join-Path (Split-Path -Parent $EvidencePath) 'prepare_call.log'
$script:releasePath = Join-Path (Split-Path -Parent $EvidencePath) 'prepare.release'
$script:prepProc = $null

function Write-Evidence([bool]$Ok, [string]$Stage, [string]$ErrorMsg) {
  $data = [ordered]@{
    ok = $Ok
    stage = $Stage
    error = $ErrorMsg
    method = $MethodName
    mode_expected = $Mode
    worklist_path = $WorklistPath
    instrument_mode_ui = $script:modeText
    states = @($script:states)
    dialogs = @($script:dialogs)
    vx_texts = @($script:vx)
    run_clicked = $script:runClicked
    run_finished = $script:runFinished
    run_finished_with_warnings = $script:runFinishedWithWarnings
    final_state = $script:finalState
    audit_file = $script:auditFile
    audit_new_lines = @($script:auditLines | ForEach-Object { [string]$_ })
    prepare_log = $script:prepLog
    prepare_log_tail = $(if (Test-Path -LiteralPath $script:prepLog) { @([System.IO.File]::ReadAllLines($script:prepLog) | Select-Object -Last 20) } else { @() })
    prepare_exit_code = $(if ($script:prepProc -and $script:prepProc.HasExited) { $script:prepProc.ExitCode } else { $null })
    ended_at = (Get-Date).ToString('o')
  }
  $json = $data | ConvertTo-Json -Depth 6
  Set-Content -Path $EvidencePath -Value $json -Encoding UTF8
}
function Fail([string]$Stage, [string]$Msg) {
  Write-Evidence $false $Stage $Msg
  if ($script:releasePath) { try { Set-Content -Path $script:releasePath -Value 'release' -Encoding UTF8 } catch { } }
  if ($script:prepProc -and -not $script:prepProc.HasExited) {
    try { $script:prepProc.WaitForExit(2000) | Out-Null; if (-not $script:prepProc.HasExited) { $script:prepProc.Kill() } } catch { }
  }
  exit 1
}

Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$root = [System.Windows.Automation.AutomationElement]::RootElement
$tc = [System.Windows.Automation.Condition]::TrueCondition
$p0 = Get-Process SystemSW -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $p0) {
  Fail 'attach' 'FluentControl is not running. Start it and wait for EditMode; simulation may be auto-started by the caller.'
}
$dir = 'C:\Program Files (x86)\Tecan\FluentControl'
Set-Location $dir
$asm = [System.Reflection.Assembly]::LoadFrom((Join-Path $dir 'Tecan.VisionX.API.V2.dll'))
$fc = [System.Activator]::CreateInstance($asm.GetType('Tecan.VisionX.API.V2.FluentControl'))
if (-not $fc.IsAttached()) { try { $fc.StartOrAttach() } catch { } }
$rt = $null
for ($i = 0; $i -lt 30 -and -not $rt; $i++) { try { $rt = $fc.GetRuntime() } catch { }; if (-not $rt) { Start-Sleep 1 } }
if (-not $rt) { Fail 'attach' 'FluentControl runtime is not available' }
$swReady = [Diagnostics.Stopwatch]::StartNew()
while ($swReady.Elapsed.TotalSeconds -lt 15) {
  try { if ($rt.IsReady()) { break } } catch { }
  Start-Sleep 1
}

function Get-SwProcess { Get-Process SystemSW -ErrorAction SilentlyContinue | Select-Object -First 1 }
function Get-MainWindow {
  $p = Get-SwProcess; if (-not $p) { return $null }
  foreach ($w in $root.FindAll([System.Windows.Automation.TreeScope]::Children, $tc)) {
    try { if ($w.Current.ProcessId -eq $p.Id -and $w.Current.Name -eq 'FluentControl') { return $w } } catch { }
  }
  return $null
}
function Find-Button([string]$Name, [string]$WindowName = 'FluentControl', [string]$AutomationId = '') {
  $p = Get-SwProcess; if (-not $p) { return $null }
  foreach ($w in $root.FindAll([System.Windows.Automation.TreeScope]::Children, $tc)) {
    try {
      if ($w.Current.ProcessId -ne $p.Id) { continue }
      if ($WindowName -and $w.Current.Name -ne $WindowName) { continue }
      foreach ($e in $w.FindAll([System.Windows.Automation.TreeScope]::Descendants, $tc)) {
        $c = $e.Current
        if ($c.ControlType.ProgrammaticName -ne 'ControlType.Button') { continue }
        if ($Name -and $c.Name -ne $Name) { continue }
        if ($AutomationId -and $c.AutomationId -ne $AutomationId) { continue }
        if ($c.IsEnabled) { return $e }
      }
    } catch { }
  }
  return $null
}
function Click-Element($Element) {
  if (-not $Element) { return $false }
  try { $Element.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); return $true } catch { return $false }
}
function Get-State {
  try { return [string]$rt.GetFluentStatus() } catch { return 'APIError' }
}
function Get-ProgressValue {
  try { return $rt.GetProgress() } catch { return -1 }
}
function Add-State([string]$Stage) {
  $s = Get-State
  if ($s -ne $script:lastState) {
    $script:states += [pscustomobject]@{ time = (Get-Date).ToString('o'); stage = $Stage; state = $s; progress = (Get-ProgressValue) }
    $script:lastState = $s
  }
  return $s
}
function Get-ModeText {
  $main = Get-MainWindow; if (-not $main) { return $null }
  try {
    foreach ($e in $main.FindAll([System.Windows.Automation.TreeScope]::Descendants, $tc)) {
      $c = $e.Current
      if ($c.AutomationId -eq 'InstrumentStatusLbl') { return [string]$c.Name }
    }
  } catch { }
  return $null
}
function Get-LatestAudit {
  $ad = 'C:\ProgramData\Tecan\VisionX\AuditTrail'
  return Get-ChildItem $ad -Filter 'AuditTrail_*.csv' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
}
function Capture-VxTexts {
  $main = Get-MainWindow; if (-not $main) { return }
  try {
    foreach ($e in $main.FindAll([System.Windows.Automation.TreeScope]::Descendants, $tc)) {
      $c = $e.Current
      if ($c.ControlType.ProgrammaticName -eq 'ControlType.Text' -and $c.Name -match '^VX_') {
        if ($script:vx -notcontains $c.Name) { $script:vx += $c.Name }
      }
    }
  } catch { }
}

# mode gate
$main = Get-MainWindow
if (-not $main) { Fail 'attach' 'FluentControl main window not found' }
$script:modeText = Get-ModeText
if (-not $script:modeText) { Fail 'mode' 'instrument mode label not found' }
if ($Mode -eq 'sim' -and $script:modeText -notmatch 'Simulated') {
  Fail 'mode' ('expected simulated mode, UI says: ' + $script:modeText + '. Switch FluentControl to simulation mode first.')
}
if ($Mode -eq 'real' -and $script:modeText -match 'Simulated') {
  Fail 'mode' ('expected real instrument mode, UI still says: ' + $script:modeText + '. Switch FluentControl to real mode with the instrument connected.')
}

$state0 = Add-State 'start'
if ($state0 -eq 'RunModeRunFinished') {
  $back = Find-Button 'Switch To Edit Mode' 'FluentControl'
  if ($back) { Click-Element $back | Out-Null; Start-Sleep 2; $state0 = Add-State 'cleanup' }
}
if ($state0 -ne 'EditMode') { Fail 'state' ('FluentControl is not in EditMode before prepare: ' + $state0) }
$methods = @($rt.GetAllRunnableMethods())
if ($methods -notcontains $MethodName) { Fail 'method' ('method not found in GetAllRunnableMethods: ' + $MethodName) }

$prepScript = Join-Path $PSScriptRoot 'prepare_call.ps1'
$prepOut = Join-Path (Split-Path -Parent $EvidencePath) 'prepare_call.stdout.log'
$prepErr = Join-Path (Split-Path -Parent $EvidencePath) 'prepare_call.stderr.log'
if (Test-Path -LiteralPath $script:releasePath) { Remove-Item -LiteralPath $script:releasePath -Force }
$prepArgs = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $prepScript, '-MethodName', $MethodName, '-LogPath', $script:prepLog, '-ReleasePath', $script:releasePath)
$script:prepProc = Start-Process -FilePath 'powershell.exe' -ArgumentList $prepArgs -WindowStyle Hidden -PassThru -RedirectStandardOutput $prepOut -RedirectStandardError $prepErr

$sw = [Diagnostics.Stopwatch]::StartNew()
$recoveryClicked = $false
$runButton = $null
$script:auditFile = $null
$script:auditLines = @()
$auditBaseCount = 0
while ($sw.Elapsed.TotalSeconds -lt $TimeoutSec) {
  if (-not $recoveryClicked) {
    $keep = Find-Button 'Keep Previous' 'FluentControl'
    if ($keep) {
      if (Click-Element $keep) { $recoveryClicked = $true; $script:dialogs += 'clicked Keep Previous'; Start-Sleep 1 }
    }
  }
  $state = Add-State 'prepare'
  $runButton = Find-Button 'Run' 'FluentControl' 'ActionButton'
  if (($state -eq 'RunModePreparingRun' -or $state -eq 'RunModePreRunChecks') -and $runButton) {
    break
  }
  if ($state -eq 'RunModeRunning') {
    $runButton = $null
    break
  }
  if ($script:prepProc.HasExited -and -not $runButton) {
    $ec = $null
    try { $ec = $script:prepProc.ExitCode } catch { }
    if ($null -ne $ec -and [int]$ec -ne 0) {
      Capture-VxTexts
      Fail 'prepare' ('prepare helper exited with code ' + $ec)
    }
  }
  if ($script:prepProc.HasExited -and $state -eq 'EditMode' -and $sw.Elapsed.TotalSeconds -gt 5) {
    Capture-VxTexts
    Fail 'prepare' 'prepare ended with FluentControl back in EditMode and no Run button'
  }
  Start-Sleep -Milliseconds 500
}
if ($script:runClicked -eq $false) {
  if ($runButton) {
    $audit = Get-LatestAudit
    if ($audit) {
      $script:auditFile = $audit.FullName
      $auditBaseCount = @(Get-Content $script:auditFile -Encoding UTF8).Count
    }
    if (-not (Click-Element $runButton)) { Fail 'run_button' 'Run button click failed' }
    $script:runClicked = $true
  } elseif ((Get-State) -eq 'RunModeRunning') {
    $audit = Get-LatestAudit
    if ($audit) { $script:auditFile = $audit.FullName; $auditBaseCount = @(Get-Content $script:auditFile -Encoding UTF8).Count }
    $script:runClicked = $true
  } else {
    Capture-VxTexts
    Fail 'run_button' ('Run button did not appear; state=' + (Get-State))
  }
}

$sw.Restart()
$finalState = $null
while ($sw.Elapsed.TotalSeconds -lt $TimeoutSec) {
  $state = Add-State 'run'
  if ($state -eq 'RunModeRunFinished') { $finalState = 'RunModeRunFinished'; break }
  if ($state -eq 'RunModeStopOnError' -or $state -eq 'EditMode' -or $state -eq 'APIError') { $finalState = $state; break }
  Start-Sleep 1
}
if (-not $finalState) { $finalState = Get-State }
$script:finalState = $finalState
if ($script:auditFile -and (Test-Path $script:auditFile)) {
  $allAudit = @(Get-Content $script:auditFile -Encoding UTF8)
  $script:auditLines = @($allAudit | Select-Object -Skip $auditBaseCount)
}
if ($finalState -eq 'RunModeRunFinished') {
  $script:runFinished = $true
  $script:runFinishedWithWarnings = [bool]($script:auditLines | Where-Object { $_ -match 'with warning' })
  $back = Find-Button 'Switch To Edit Mode' 'FluentControl'
  if ($back) {
    Click-Element $back | Out-Null
    $swBack = [Diagnostics.Stopwatch]::StartNew()
    while ($swBack.Elapsed.TotalSeconds -lt 30) {
      $s = Add-State 'post_run'
      if ($s -eq 'EditMode') { break }
      Start-Sleep 1
    }
  }
  if ($script:releasePath) { try { Set-Content -Path $script:releasePath -Value 'release' -Encoding UTF8 } catch { } }
  if ($script:prepProc -and -not $script:prepProc.HasExited) { try { $script:prepProc.WaitForExit(5000) | Out-Null; if (-not $script:prepProc.HasExited) { $script:prepProc.Kill() } } catch { } }
  Write-Evidence $true '' ''
  exit 0
} else {
  Capture-VxTexts
  if ($script:releasePath) { try { Set-Content -Path $script:releasePath -Value 'release' -Encoding UTF8 } catch { } }
  if ($script:prepProc -and -not $script:prepProc.HasExited) { try { $script:prepProc.Kill() } catch { } }
  Write-Evidence $false 'run' ('run ended in state ' + $finalState)
  exit 1
}
