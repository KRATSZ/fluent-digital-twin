# Probe: actually construct Tecan World and Initialize() it
$ErrorActionPreference = "Continue"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$CORE = "C:\Program Files (x86)\Common Files\Tecan\Core"
$RECENT = Join-Path $CORE "Recent"
$FC = "C:\Program Files (x86)\Tecan\FluentControl"
$dirs = @($RECENT, $CORE, $FC, (Join-Path $RECENT "dll"))

# 1) 无条件加载所有 Tecan 相关 dll（LoadFrom 同目录会自动找到依赖）
$loaded = 0
foreach ($d in $dirs) {
  if (-not (Test-Path -LiteralPath $d)) { continue }
  foreach ($f in (Get-ChildItem -LiteralPath $d -Filter "*.dll" -ErrorAction SilentlyContinue)) {
    try { [void][System.Reflection.Assembly]::LoadFrom($f.FullName); $loaded++ } catch {}
  }
}
Write-Output ("[1] assemblies loaded = " + $loaded)

function FindType([string]$full) {
  foreach ($a in [AppDomain]::CurrentDomain.GetAssemblies()) {
    $x = $null
    try { $x = $a.GetType($full) } catch {}
    if ($x) { return $x }
  }
  return $null
}

$worldType = FindType "Tecan.Core.Simulator.World.World"
if (-not $worldType) { Write-Output "[!] World type missing"; exit 1 }
Write-Output ("[2] World type = " + $worldType.AssemblyQualifiedName)

# 2) 尝试构造
Write-Output "[3] constructing World() ..."
$world = $null
try {
  $world = [Activator]::CreateInstance($worldType)
  Write-Output ("    OK  instance = " + $world.GetType().FullName)
} catch {
  Write-Output ("    FAIL ctor: " + $_.Exception.GetType().Name)
  Write-Output ("         msg: " + $_.Exception.Message)
  if ($_.Exception.InnerException) { Write-Output ("         inner: " + $_.Exception.InnerException.Message) }
  exit 1
}

# 3) 尝试 Initialize
Write-Output "[4] calling Initialize() ..."
try {
  $world.Initialize()
  Write-Output "    OK  Initialize() returned"
} catch {
  Write-Output ("    FAIL Initialize: " + $_.Exception.GetType().Name)
  Write-Output ("         msg: " + $_.Exception.Message)
  $ie = $_.Exception.InnerException
  $depth = 0
  while ($ie -and $depth -lt 4) {
    Write-Output ("         inner[" + $depth + "]: " + $ie.GetType().Name + " - " + $ie.Message)
    $ie = $ie.InnerException
    $depth++
  }
}

# 4) 看世界对象
Write-Output "[5] GetWorldObjects() ..."
try {
  $objs = $world.GetWorldObjects()
  Write-Output ("    count = " + $objs.Count)
  $i = 0
  foreach ($k in $objs.Keys) {
    if ($i -ge 10) { break }
    Write-Output ("      key=" + $k + "  val=" + $objs[$k].GetType().Name)
    $i++
  }
} catch {
  Write-Output ("    FAIL GetWorldObjects: " + $_.Exception.Message)
}

# 5) 尝试录制
Write-Output "[6] StartRecording() ..."
try {
  $world.StartRecording()
  Write-Output "    OK  recording started"
  $world.StopRecording()
  Write-Output "    OK  recording stopped"
} catch {
  Write-Output ("    FAIL StartRecording: " + $_.Exception.Message)
}

Write-Output "[7] Terminate() ..."
try { $world.Terminate(); Write-Output "    OK" } catch { Write-Output ("    FAIL: " + $_.Exception.Message) }
Write-Output "[done]"
