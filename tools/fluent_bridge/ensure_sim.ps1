param(
  [Parameter(Mandatory=$true)][string]$LogPath,
  [int]$TimeoutSec = 180
)
$ErrorActionPreference = 'Continue'
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $LogPath) | Out-Null
Set-Content -Path $LogPath -Value '' -Encoding UTF8
function L($m) { Add-Content -Path $LogPath -Value ((Get-Date -Format 'HH:mm:ss') + '  ' + $m) -Encoding UTF8 }

Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$root = [System.Windows.Automation.AutomationElement]::RootElement
$tc = [System.Windows.Automation.Condition]::TrueCondition

function SwProc { Get-Process SystemSW -ErrorAction SilentlyContinue | Select-Object -First 1 }
function GetWinList {
  $p = SwProc
  if (-not $p) { return @() }
  $list = @()
  try {
    foreach ($w in $root.FindAll([System.Windows.Automation.TreeScope]::Children, $tc)) {
      try { if ($w.Current.ProcessId -eq $p.Id) { $list += $w } } catch { }
    }
  } catch { }
  return $list
}
function HasWindow([string]$Name) {
  foreach ($w in GetWinList) {
    try { if ($w.Current.Name -eq $Name) { return $true } } catch { }
  }
  return $false
}
function ClickWindowButton([string]$WindowName, [string]$ButtonName, [string]$AutomationId = '') {
  foreach ($w in GetWinList) {
    try {
      if ($w.Current.Name -ne $WindowName) { continue }
      foreach ($e in $w.FindAll([System.Windows.Automation.TreeScope]::Descendants, $tc)) {
        $c = $e.Current
        if ($c.ControlType.ProgrammaticName -ne 'ControlType.Button') { continue }
        if ($ButtonName -and $c.Name -ne $ButtonName) { continue }
        if ($AutomationId -and $c.AutomationId -ne $AutomationId) { continue }
        if (-not $c.IsEnabled) { continue }
        try {
          $e.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
          return $true
        } catch { }
      }
    } catch { }
  }
  return $false
}

if (HasWindow 'FluentControl') {
  L 'FluentControl already running'
  exit 0
}

if (-not (SwProc)) {
  L 'starting SystemSW -sim'
  try {
    Start-Process -FilePath 'C:\Program Files (x86)\Tecan\FluentControl\SystemSW.exe' `
      -ArgumentList '-sim' -WorkingDirectory 'C:\Program Files (x86)\Tecan\FluentControl'
  } catch {
    L ('start failed: ' + $_.Exception.Message)
    exit 2
  }
  Start-Sleep 2
}

$sw = [Diagnostics.Stopwatch]::StartNew()
$main = $false
while ($sw.Elapsed.TotalSeconds -lt $TimeoutSec) {
  Start-Sleep 2
  if (-not (SwProc)) {
    L 'SystemSW process disappeared'
    exit 2
  }
  # TouchTools startup screen: click Continue whenever it is present.
  foreach ($w in GetWinList) {
    try {
      if ($w.Current.Name -ne 'TouchTools') { continue }
      foreach ($e in $w.FindAll([System.Windows.Automation.TreeScope]::Descendants, $tc)) {
        $c = $e.Current
        if ($c.ControlType.ProgrammaticName -eq 'ControlType.Button' -and $c.Name -eq 'Continue' -and $c.IsEnabled) {
          try {
            $e.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
            L ('clicked Continue at ' + [int]$sw.Elapsed.TotalSeconds + 's')
          } catch { }
        }
      }
    } catch { }
  }
  if ((HasWindow 'FluentControl') -and -not (HasWindow 'FluentControl Startup Window')) {
    $main = $true
    break
  }
}
if (-not $main) {
  L 'timeout waiting for FluentControl main window'
  exit 1
}
L ('main window ready at ' + [int]$sw.Elapsed.TotalSeconds + 's')

# Dismiss the startup notice if it is present. Only FluentControl's OK is clicked;
# TouchTools may show a method starter with an Ok button that we must not accept.
Start-Sleep 3
foreach ($i in 1..2) {
  if (ClickWindowButton 'FluentControl' 'OK') { L ('clicked OK (' + $i + ')') }
  Start-Sleep 2
}
L 'RESULT=OK'
exit 0
