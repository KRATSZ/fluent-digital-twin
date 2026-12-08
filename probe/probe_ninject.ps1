# Probe: find Ninject modules / kernel bootstrapping used by the simulator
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
$nimod = FindType "Ninject.Modules.NinjectModule"
Write-Output ("NinjectModule base found = " + ($nimod -ne $null))

Write-Output ""
Write-Output "=========== types deriving from NinjectModule ==========="
$found = New-Object System.Collections.ArrayList
foreach ($a in [AppDomain]::CurrentDomain.GetAssemblies()) {
  $n = $a.GetName().Name
  if ($n -notlike "Tecan*") { continue }
  $ts = $null; try { $ts = $a.GetTypes() } catch { continue }
  foreach ($t in $ts) {
    if (-not $t.IsClass -or $t.IsAbstract) { continue }
    $b = $t.BaseType
    while ($b) {
      if ($b.FullName -eq "Ninject.Modules.NinjectModule") { [void]$found.Add($t); break }
      $b = $b.BaseType
    }
  }
}
Write-Output ("  count = " + $found.Count)
foreach ($t in $found) { Write-Output ("    " + $t.Assembly.GetName().Name + " :: " + $t.FullName) }

Write-Output ""
Write-Output "=========== ConfigurationBuilderManager ==========="
$cbm = FindType "Tecan.Core.Simulator.Shared.Configuration.ConfigurationBuilderManager"
if ($cbm) {
  Write-Output ("  " + $cbm.FullName + "  abstract=" + $cbm.IsAbstract)
  foreach ($c in $cbm.GetConstructors($bf::Instance -bor $bf::Public -bor $bf::NonPublic)) {
    $ps = ($c.GetParameters() | ForEach-Object { $_.ParameterType.Name }) -join ","
    Write-Output ("    ctor(" + $ps + ")")
  }
  foreach ($m in $cbm.GetMethods($bf::Instance -bor $bf::Static -bor $bf::Public -bor $bf::NonPublic -bor $bf::DeclaredOnly)) {
    if ($m.Name -like "get_*" -or $m.Name -like "set_*") { continue }
    $ps = ($m.GetParameters() | ForEach-Object { $_.ParameterType.Name }) -join ","
    $st = if ($m.IsStatic) { "static " } else { "" }
    Write-Output ("    " + $st + $m.ReturnType.Name + " " + $m.Name + "(" + $ps + ")")
  }
} else { Write-Output "  NOT FOUND" }

Write-Output ""
Write-Output "=========== static members of Tecan.* returning IKernel/IResolutionRoot ==========="
foreach ($a in [AppDomain]::CurrentDomain.GetAssemblies()) {
  $n = $a.GetName().Name
  if ($n -notlike "Tecan*") { continue }
  $ts = $null; try { $ts = $a.GetTypes() } catch { continue }
  foreach ($t in $ts) {
    if (-not $t.IsPublic) { continue }
    $props = $null; try { $props = $t.GetProperties($bf::Static -bor $bf::Public) } catch { continue }
    foreach ($p in $props) {
      if ($p.PropertyType.Name -match "IKernel|IResolutionRoot|StandardKernel") {
        Write-Output ("    " + $n + " :: " + $t.FullName + "." + $p.Name + " : " + $p.PropertyType.Name)
      }
    }
    $fs = $null; try { $fs = $t.GetFields($bf::Static -bor $bf::Public) } catch { continue }
    foreach ($f in $fs) {
      if ($f.FieldType.Name -match "IKernel|IResolutionRoot|StandardKernel") {
        Write-Output ("    " + $n + " :: " + $t.FullName + "." + $f.Name + " : " + $f.FieldType.Name)
      }
    }
  }
}
Write-Output "[done]"
