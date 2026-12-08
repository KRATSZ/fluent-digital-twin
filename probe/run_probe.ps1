$ErrorActionPreference = "Continue"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$core = "C:\Program Files (x86)\Common Files\Tecan\Core"

# 编译 C# 探针
$cs = "D:\RE\fluentai-ot\probe\probe_kernel.cs"
$dll = "D:\RE\fluentai-ot\probe\TecanProbe.dll"
$csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path -LiteralPath $csc)) { Write-Output "[!] csc not found"; exit 1 }
& $csc /nologo /target:library /out:$dll $cs 2>&1 | Select-Object -First 10
if (-not (Test-Path -LiteralPath $dll)) { Write-Output "[!] compile failed"; exit 1 }
Write-Output ("[0] compiled -> " + $dll)

# 加载并运行
$asm = [System.Reflection.Assembly]::LoadFrom($dll)
$t = $asm.GetType("TecanProbe")
$t.GetMethod("Setup").Invoke($null, @([object]$core)) | Out-Null
$rc = $t.GetMethod("Run").Invoke($null, $null)
Write-Output ("[exit] " + $rc)
