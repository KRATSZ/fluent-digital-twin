# Probe: ResolutionRootLocator - can we inject our own kernel?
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

$loc = FindType "Tecan.CommonComponents.DriverLoading.ResolutionRootLocator"
Write-Output "=========== ResolutionRootLocator ==========="
if (-not $loc) { Write-Output "  NOT FOUND"; exit 1 }
Write-Output ("  " + $loc.FullName + "  public=" + $loc.IsPublic + " abstract=" + $loc.IsAbstract + " static=" + $loc.IsAbstract)

Write-Output "  --- static fields ---"
foreach ($f in $loc.GetFields($bf::Static -bor $bf::Public -bor $bf::NonPublic)) {
  Write-Output ("    " + $f.FieldType.Name + " " + $f.Name + "  readonly=" + $f.IsInitOnly)
}
Write-Output "  --- static properties ---"
foreach ($p in $loc.GetProperties($bf::Static -bor $bf::Public -bor $bf::NonPublic)) {
  $hasSet = $p.GetSetMethod($true) -ne $null
  Write-Output ("    " + $p.PropertyType.Name + " " + $p.Name + "  settable=" + $hasSet)
}
Write-Output "  --- static methods ---"
foreach ($m in $loc.GetMethods($bf::Static -bor $bf::Public -bor $bf::NonPublic -bor $bf::DeclaredOnly)) {
  if ($m.Name -like "get_*" -or $m.Name -like "set_*") { continue }
  $ps = ($m.GetParameters() | ForEach-Object { $_.ParameterType.Name + " " + $_.Name }) -join ","
  Write-Output ("    " + $m.ReturnType.Name + " " + $m.Name + "(" + $ps + ")")
}
Write-Output "  --- ctors ---"
foreach ($c in $loc.GetConstructors($bf::Instance -bor $bf::Public -bor $bf::NonPublic)) {
  $ps = ($c.GetParameters() | ForEach-Object { $_.ParameterType.Name }) -join ","
  Write-Output ("    ctor(" + $ps + ")")
}

Write-Output ""
Write-Output "=========== current value ==========="
try {
  $cur = $loc.GetProperty("ResolutionRoot", $bf::Static -bor $bf::Public -bor $bf::NonPublic).GetValue($null, $null)
  Write-Output ("  current = " + $(if ($cur) { $cur.GetType().FullName } else { "NULL" }))
} catch {
  Write-Output ("  read failed: " + $_.Exception.Message)
}

Write-Output ""
Write-Output "=========== Simulation / Simulator ninject modules (full names) ==========="
foreach ($a in [AppDomain]::CurrentDomain.GetAssemblies()) {
  $n = $a.GetName().Name
  if ($n -notlike "Tecan.Core.Sim*" -and $n -notlike "Tecan.Core.Simulation*") { continue }
  $ts = $null; try { $ts = $a.GetTypes() } catch { continue }
  foreach ($t in $ts) {
    if (-not $t.IsClass -or $t.IsAbstract) { continue }
    $b = $t.BaseType
    while ($b) {
      if ($b.FullName -eq "Ninject.Modules.NinjectModule") { Write-Output ("  " + $t.AssemblyQualifiedName); break }
      $b = $b.BaseType
    }
  }
}
Write-Output "[done]"
