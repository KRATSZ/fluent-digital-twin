# LabscriptAI-fluent installer / launcher
# Usage:  .\install.ps1 [-Port 8787] [-NoBrowser] [-SkipDeps] [-CheckOnly]

param(
  [int]$Port = 8787,
  [switch]$NoBrowser,
  [switch]$SkipDeps,
  [switch]$CheckOnly
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$srv  = Join-Path $root "servers\fluent-mcp"
$bin  = Join-Path $root "assets\meshes"

Write-Host "==============================================" -ForegroundColor Cyan
Write-Host "  LabscriptAI-fluent" -ForegroundColor Cyan
Write-Host "==============================================" -ForegroundColor Cyan

# ---- 1. Python ----
$py = $null
foreach ($cand in @("python", "python3", "py")) {
  $cmd = Get-Command $cand -ErrorAction SilentlyContinue
  if ($cmd) { $py = $cmd.Source; break }
}
if (-not $py) {
  Write-Host "  [X] Python not found. Install Python 3.9+ and add it to PATH." -ForegroundColor Red
  exit 1
}
$pyVer = (& $py --version 2>&1 | Out-String).Trim()
Write-Host "  [OK] $pyVer"
Write-Host "       $py"

# ---- 2. Dependencies ----
if (-not $SkipDeps) {
  Write-Host "  Checking dependencies ..."
  $probe = Join-Path $root "tools\check_deps.py"
  if (-not (Test-Path -LiteralPath $probe)) {
    Write-Host "  [!] tools\check_deps.py missing, skipping dependency check" -ForegroundColor Yellow
  }
  else {
    $miss = (& $py $probe --python 2>$null | Out-String).Trim()
    if ($miss) {
      Write-Host "  [..] missing: $miss -> installing" -ForegroundColor Yellow
      & $py -m pip install --quiet $miss.Split(" ")
      if ($LASTEXITCODE -ne 0) {
        Write-Host "  [!] pip install failed; use -SkipDeps to skip (preview needs numpy)" -ForegroundColor Yellow
      }
      else {
        Write-Host "  [OK] dependencies installed"
      }
    }
    else {
      Write-Host "  [OK] dependencies satisfied"
    }
  }
}

# ---- 3. Assets ----
Write-Host "  Checking assets ..."
if (Test-Path -LiteralPath $bin) {
  $n = @(Get-ChildItem -LiteralPath $bin -Filter *.bin).Count
  Write-Host "  [OK] meshes: $n (assets\meshes)"
}
else {
  Write-Host "  [!] assets\meshes missing -> run  python tools\run_all.py" -ForegroundColor Yellow
}
# 手臂模型来自软件本体（不是我们导出的），由 check_deps 一并体检
# 路径与 Python 侧同源：环境变量 FLUENT_META，缺省用 Tecan 的标准安装位
$meta = if ($env:FLUENT_META) { $env:FLUENT_META } else { "C:\Program Files (x86)\Common Files\Tecan\Core\Recent\Data\meta" }
if (Test-Path -LiteralPath $meta) {
  Write-Host "  [OK] instrument models found (Tecan meta)"
}
else {
  Write-Host "  [!] Tecan meta not found; arm models unavailable (3D will show deck only)" -ForegroundColor Yellow
}

# ---- 4. Selftest ----
Write-Host "  Running selftest ..."
$selftest = Join-Path $srv "mcp_server.py"
if (Test-Path -LiteralPath $selftest) {
  Push-Location $srv
  $st = (& $py $selftest --selftest 2>&1 | Out-String)
  Pop-Location
  if ($st -match "MCP") {
    Write-Host "  [OK] selftest passed"
  }
  else {
    Write-Host "  [!] selftest output tail:" -ForegroundColor Yellow
    ($st -split "`n" | Select-Object -Last 6) | ForEach-Object { Write-Host "      $_" }
  }
}
else {
  Write-Host "  [!] mcp_server.py not found" -ForegroundColor Yellow
}

if ($CheckOnly) {
  Write-Host "==============================================" -ForegroundColor Cyan
  Write-Host "  Check finished (service not started)"
  exit 0
}

# ---- 5. Launch ----
Write-Host ""
Write-Host "  Starting http://127.0.0.1:$Port/" -ForegroundColor Green
Write-Host "  Press Ctrl+C to stop"
Write-Host "==============================================" -ForegroundColor Cyan

Push-Location $srv
try {
  $srvArgs = @("server.py", "--port", "$Port")
  if ($NoBrowser) { $srvArgs += "--no-browser" }
  & $py @srvArgs
}
finally {
  Pop-Location
}
