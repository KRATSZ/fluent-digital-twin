param(
  [Parameter(Mandatory=$true)][string]$MethodName,
  [Parameter(Mandatory=$true)][string]$LogPath,
  [string]$ReleasePath = ''
)
$ErrorActionPreference = 'Continue'
Set-Content -Path $LogPath -Value '' -Encoding UTF8
function L($m) { Add-Content -Path $LogPath -Value ((Get-Date -Format 'HH:mm:ss.fff') + '  ' + $m) -Encoding UTF8 }
if (-not (Get-Process SystemSW -ErrorAction SilentlyContinue)) {
  L 'no SystemSW process'
  exit 2
}
$dir = 'C:\Program Files (x86)\Tecan\FluentControl'
Set-Location $dir
$asm = [System.Reflection.Assembly]::LoadFrom((Join-Path $dir 'Tecan.VisionX.API.V2.dll'))
$fc = [System.Activator]::CreateInstance($asm.GetType('Tecan.VisionX.API.V2.FluentControl'))
if (-not $fc.IsAttached()) { try { $fc.StartOrAttach() } catch { } }
$rt = $null
for ($i = 0; $i -lt 30 -and -not $rt; $i++) { try { $rt = $fc.GetRuntime() } catch { }; if (-not $rt) { Start-Sleep 1 } }
if (-not $rt) { L 'runtime null'; exit 2 }
L ('before: ' + $rt.GetFluentStatus())
$sw = [Diagnostics.Stopwatch]::StartNew()
try {
  $rt.PrepareMethod($MethodName)
  L ('prepare-returned after ' + [int]$sw.Elapsed.TotalSeconds + 's')
} catch {
  $e = $_.Exception; $msg = ''
  while ($e) { $msg += '[' + $e.GetType().Name + '] ' + $e.Message + ' ;; '; $e = $e.InnerException }
  L ('prepare-error: ' + $msg)
  exit 3
}
# Keep the API connection alive through the UI transition. Exiting immediately
# here was observed to coincide with an unhandled exception in FluentControl.
if ($ReleasePath) {
  $hold = [Diagnostics.Stopwatch]::StartNew()
  $tick = 0
  while (-not (Test-Path -LiteralPath $ReleasePath) -and $hold.Elapsed.TotalSeconds -lt 360) {
    Start-Sleep 2
    $tick += 2
    if ($tick % 10 -eq 0) {
      try { L ('held state=' + $rt.GetFluentStatus()) } catch { L 'held state-error' }
    }
  }
  L 'released'
}
exit 0
