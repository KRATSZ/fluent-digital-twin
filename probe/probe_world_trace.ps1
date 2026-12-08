# Probe: full stack trace of World ctor failure + find what it needs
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
function FindType([string]$full) {
  foreach ($a in [AppDomain]::CurrentDomain.GetAssemblies()) {
    $x = $null; try { $x = $a.GetType($full) } catch {}
    if ($x) { return $x }
  }
  return $null
}
$wt = FindType "Tecan.Core.Simulator.World.World"

Write-Output "=========== full stack trace ==========="
try { $w = [Activator]::CreateInstance($wt) }
catch {
  $e = $_.Exception
  $d = 0
  while ($e -and $d -lt 8) {
    Write-Output ("[" + $d + "] " + $e.GetType().FullName)
    Write-Output ("     " + $e.Message)
    if ($e.StackTrace) {
      $lines = $e.StackTrace -split "`r?`n"
      foreach ($l in ($lines | Select-Object -First 12)) { Write-Output ("       " + $l.Trim()) }
    }
    $e = $e.InnerException; $d++
  }
}

Write-Output ""
Write-Output "=========== World private fields ==========="
foreach ($f in $wt.GetFields($bf::Instance -bor $bf::Static -bor $bf::Public -bor $bf::NonPublic)) {
  $st = if ($f.IsStatic) { "static " } else { "" }
  Write-Output ("  " + $st + $f.FieldType.Name + " " + $f.Name)
}

Write-Output ""
Write-Output "=========== World properties ==========="
foreach ($p in $wt.GetProperties($bf::Instance -bor $bf::Static -bor $bf::Public -bor $bf::NonPublic)) {
  Write-Output ("  " + $p.PropertyType.Name + " " + $p.Name + "  (get=" + ($p.GetGetMethod($true) -ne $null) + ")")
}

Write-Output ""
Write-Output "=========== Ninject related types in Tecan.Core.Simulator.* ==========="
foreach ($a in [AppDomain]::CurrentDomain.GetAssemblies()) {
  if ($a.GetName().Name -notlike "Tecan.Core.Simulator*") { continue }
  $ts = $null; try { $ts = $a.GetTypes() } catch { continue }
  foreach ($t in $ts) {
    if ($t.Name -match "Module|Ninject|Kernel|Factory|Provider|Context|Builder|Initializ") {
      Write-Output ("  " + $a.GetName().Name + " :: " + $t.FullName)
    }
  }
}

Write-Output ""
Write-Output "=========== any World-like factory/initializer ==========="
foreach ($a in [AppDomain]::CurrentDomain.GetAssemblies()) {
  $n = $a.GetName().Name
  if ($n -notlike "Tecan*") { continue }
  $ts = $null; try { $ts = $a.GetTypes() } catch { continue }
  foreach ($t in $ts) {
    if (-not $t.IsPublic) { continue }
    if ($t.Name -match "^WorldFactory|WorldBuilder|WorldInitializer|^WorldContext|SimulatorFactory") {
      Write-Output ("  " + $n + " :: " + $t.FullName)
    }
  }
}
