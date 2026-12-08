# Probe 2.1 / 2.2 / 2.3 : can Tecan simulator stack run standalone?
$ErrorActionPreference = "Continue"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$CORE = "C:\Program Files (x86)\Common Files\Tecan\Core"
$RECENT = Join-Path $CORE "Recent"
$FC = "C:\Program Files (x86)\Tecan\FluentControl"

$dirs = @($RECENT, $CORE, $FC, (Join-Path $RECENT "dll"))

# ---- loose binder so version mismatches don't block reflection ----
Add-Type -TypeDefinition @"
using System;
using System.Collections.Generic;
using System.Reflection;
using System.Runtime.Serialization;
public class LooseBinder9 : SerializationBinder {
    public static Dictionary<string, Type> ByFull = new Dictionary<string, Type>();
    public static Dictionary<string, Type> BySimple = new Dictionary<string, Type>();
    public static int Built = 0;
    public void Build() {
        foreach (var a in AppDomain.CurrentDomain.GetAssemblies()) {
            Type[] ts;
            try { ts = a.GetTypes(); } catch { continue; }
            foreach (var t in ts) {
                if (t.FullName == null) continue;
                if (!ByFull.ContainsKey(t.FullName)) ByFull[t.FullName] = t;
                if (!BySimple.ContainsKey(t.Name)) BySimple[t.Name] = t;
            }
        }
        Built = ByFull.Count;
    }
    public override Type BindToType(string an, string tn) {
        Type t;
        if (ByFull.TryGetValue(tn, out t)) return t;
        string s = tn; int i = s.IndexOf(',');
        if (i > 0) s = s.Substring(0, i);
        if (ByFull.TryGetValue(s, out t)) return t;
        int dot = s.LastIndexOf('.');
        string sh = dot >= 0 ? s.Substring(dot + 1) : s;
        if (BySimple.TryGetValue(sh, out t)) return t;
        return null;
    }
}
public class ProbeAsm {
    public static Assembly Resolve(object s, ResolveEventArgs e) {
        try {
            var an = new AssemblyName(e.Name);
            foreach (var d in ProbeDirs) {
                var p = System.IO.Path.Combine(d, an.Name + ".dll");
                if (System.IO.File.Exists(p)) return Assembly.LoadFrom(p);
            }
        } catch {}
        return null;
    }
    public static string[] ProbeDirs = new string[0];
}
"@

[ProbeAsm]::ProbeDirs = $dirs
[AppDomain]::CurrentDomain.add_AssemblyResolve([ResolveEventHandler][ProbeAsm]::Resolve)

$loaded = 0
foreach ($d in $dirs) {
  if (-not (Test-Path -LiteralPath $d)) { continue }
  foreach ($f in (Get-ChildItem -LiteralPath $d -Filter "*.dll" -ErrorAction SilentlyContinue)) {
    try { [void][System.Reflection.Assembly]::LoadFrom($f.FullName); $loaded++ } catch {}
  }
}
Write-Output ("[probe] assemblies loaded = " + $loaded)

$bf = [System.Reflection.BindingFlags]
function FindType([string]$full) {
  foreach ($a in [AppDomain]::CurrentDomain.GetAssemblies()) {
    $x = $null
    try { $x = $a.GetType($full) } catch {}
    if ($x) { return $x }
  }
  return $null
}

Write-Output ""
Write-Output "================ 2.1 Simulator.World ================"
$world = FindType "Tecan.Core.Simulator.World.World"
if ($world) {
  Write-Output ("  World type FOUND: " + $world.FullName + "  abstract=" + $world.IsAbstract + " public=" + $world.IsPublic)
  Write-Output "  --- ctors ---"
  foreach ($c in $world.GetConstructors($bf::Instance -bor $bf::Public -bor $bf::NonPublic)) {
    $ps = ($c.GetParameters() | ForEach-Object { $_.ParameterType.Name }) -join ","
    Write-Output ("    ctor(" + $ps + ")")
  }
  Write-Output "  --- public methods (declared) ---"
  foreach ($m in $world.GetMethods($bf::Instance -bor $bf::Static -bor $bf::Public -bor $bf::DeclaredOnly)) {
    if ($m.Name -like "get_*" -or $m.Name -like "set_*") { continue }
    $ps = ($m.GetParameters() | ForEach-Object { $_.ParameterType.Name }) -join ","
    $st = if ($m.IsStatic) { "static " } else { "" }
    Write-Output ("    " + $st + $m.ReturnType.Name + " " + $m.Name + "(" + $ps + ")")
  }
} else {
  Write-Output "  World type NOT FOUND"
}

Write-Output ""
Write-Output "================ all Tecan.Core.Simulator.* types ================"
$simTypes = New-Object System.Collections.ArrayList
foreach ($a in [AppDomain]::CurrentDomain.GetAssemblies()) {
  $n = $a.GetName().Name
  if ($n -notlike "Tecan.Core.Simulator*") { continue }
  $ts = $null
  try { $ts = $a.GetTypes() } catch { continue }
  foreach ($t in $ts) { if ($t.IsPublic) { [void]$simTypes.Add($t) } }
}
Write-Output ("  public types = " + $simTypes.Count)
foreach ($t in ($simTypes | Select-Object -First 60)) {
  Write-Output ("    " + $t.FullName)
}
