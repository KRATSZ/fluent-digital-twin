# DECISIVE: build kernel -> set ResolutionRootLocator -> new World() -> Initialize()
$ErrorActionPreference = "Continue"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$CORE = "C:\Program Files (x86)\Common Files\Tecan\Core"
$RECENT = Join-Path $CORE "Recent"
$dirs = @($RECENT, $CORE, "C:\Program Files (x86)\Tecan\FluentControl", (Join-Path $RECENT "dll"))
foreach ($d in $dirs) {
  if (-not (Test-Path -LiteralPath $d)) { continue }
  foreach ($f in (Get-ChildItem -LiteralPath $d -Filter "*.dll" -ErrorAction SilentlyContinue)) {
    try { [void][System.Reflection.Assembly]::LoadFrom($f.FullName) } catch {}
  }
}
$bf = [System.Reflection.BindingFlags]
$inst = $bf::Instance -bor $bf::Public -bor $bf::NonPublic
$stat = $bf::Static -bor $bf::Public -bor $bf::NonPublic

function FindType([string]$full) {
  foreach ($a in [AppDomain]::CurrentDomain.GetAssemblies()) {
    $x = $null; try { $x = $a.GetType($full) } catch {}
    if ($x) { return $x }
  }
  return $null
}
function ShowErr($label, $e) {
  Write-Output ("    !! " + $label + " : " + $e.GetType().Name)
  $cur = $e; $d = 0
  while ($cur -and $d -lt 6) {
    Write-Output ("       [" + $d + "] " + $cur.Message.Replace("`r"," ").Replace("`n"," "))
    $st = $cur.StackTrace
    if ($st) {
      $first = ($st -split "`r?`n" | Where-Object { $_ -match "at " } | Select-Object -First 6)
      foreach ($l in $first) { Write-Output ("           " + $l.Trim()) }
    }
    $cur = $cur.InnerException; $d++
  }
}

# --- build kernel ---
$skType = FindType "Ninject.StandardKernel"
if (-not $skType) { Write-Output "[!] Ninject.StandardKernel not found"; exit 1 }
Write-Output ("[1] StandardKernel type = " + $skType.AssemblyQualifiedName)

$modType = FindType "Tecan.Core.Simulation.Infrastructure.SimulationSharedNinjectModule"
Write-Output ("[2] SimulationSharedNinjectModule = " + $(if ($modType) { "found" } else { "MISSING" }))

$moduleNames = @(
  "Tecan.Core.Simulation.Infrastructure.SimulationSharedNinjectModule",
  "Tecan.Core.Logging.Infrastructure.StandardSharedModule",
  "Tecan.Core.Instrument.Shared.DI.InstrumentSharedNinjectModule",
  "Tecan.Core.Instrument.Devices.DI.SharedNinjectModule"
)
$mods = @()
foreach ($n in $moduleNames) {
  $t = FindType $n
  if (-not $t) { Write-Output ("    module missing: " + $n); continue }
  try {
    $m = [Activator]::CreateInstance($t)
    $mods += $m
    Write-Output ("    module OK: " + $t.Name)
  } catch {
    Write-Output ("    module FAIL " + $t.Name + " : " + $_.Exception.Message)
  }
}

Write-Output ("[3] building kernel with " + $mods.Count + " module(s) ...")
$kernel = $null
try {
  # Ninject.StandardKernel has ctor(params INinjectModule[])
  $arr = [Array]::CreateInstance($mods[0].GetType().GetInterfaces()[0], $mods.Count)
  for ($i = 0; $i -lt $mods.Count; $i++) { $arr.SetValue($mods[$i], $i) }
  $kernel = [Activator]::CreateInstance($skType, @([object]$arr))
  Write-Output ("    kernel built = " + $kernel.GetType().FullName)
} catch {
  ShowErr "kernel build" $_.Exception
  # fallback: no modules
  try {
    $kernel = [Activator]::CreateInstance($skType)
    Write-Output "    fallback empty kernel built"
  } catch { Write-Output ("    empty kernel also failed: " + $_.Exception.Message) }
}

if (-not $kernel) { Write-Output "[!] no kernel"; exit 1 }

# --- set ResolutionRootLocator.ResolutionRoot ---
$loc = FindType "Tecan.CommonComponents.DriverLoading.ResolutionRootLocator"
$prop = $loc.GetProperty("ResolutionRoot", $stat)
Write-Output ("[4] setting ResolutionRootLocator.ResolutionRoot ...")
try {
  $prop.SetValue($null, $kernel, $null)
  $cur = $prop.GetValue($null, $null)
  Write-Output ("    OK  now = " + $(if ($cur) { $cur.GetType().FullName } else { "NULL" }))
} catch {
  ShowErr "set ResolutionRoot" $_.Exception
}

# --- construct World ---
$wt = FindType "Tecan.Core.Simulator.World.World"
Write-Output ("[5] new World() ...")
$world = $null
try {
  $world = [Activator]::CreateInstance($wt)
  Write-Output ("    OK   " + $world.GetType().FullName)
} catch {
  ShowErr "new World()" $_.Exception
  exit 1
}

# --- Initialize ---
Write-Output ("[6] World.Initialize() ...")
try {
  $world.Initialize()
  Write-Output "    OK   Initialize() returned"
} catch {
  ShowErr "Initialize()" $_.Exception
}

# --- inspect ---
Write-Output ("[7] GetWorldObjects() ...")
try {
  $objs = $world.GetWorldObjects()
  Write-Output ("    count = " + $objs.Count)
  $i = 0
  foreach ($k in $objs.Keys) {
    if ($i -ge 8) { break }
    Write-Output ("      " + $k + " -> " + $objs[$k].GetType().FullName)
    $i++
  }
} catch { ShowErr "GetWorldObjects" $_.Exception }

Write-Output ("[8] StartRecording() ...")
try {
  $world.StartRecording(); Write-Output "    OK started"
  $world.StopRecording();  Write-Output "    OK stopped"
} catch { ShowErr "recording" $_.Exception }

Write-Output "[done]"
