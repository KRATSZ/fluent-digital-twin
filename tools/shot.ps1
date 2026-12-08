# 用 PrintWindow 抓窗口自身内容（不受遮挡影响）
# 用法: .\shot.ps1 -Hwnd 0x510428 -Out .\out\x.png
param(
  [Parameter(Mandatory=$true)][string]$Hwnd,
  [Parameter(Mandatory=$true)][string]$Out
)

$ErrorActionPreference = "Stop"

Add-Type -AssemblyName System.Drawing
Add-Type @"
using System;
using System.Runtime.InteropServices;

public class PW {
  [StructLayout(LayoutKind.Sequential)]
  public struct RECT { public int Left, Top, Right, Bottom; }

  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr hdc, uint flags);
  [DllImport("user32.dll")] public static extern bool IsWindow(IntPtr h);

  public const uint PW_CLIENTONLY = 0x1;
  public const uint PW_RENDERFULLCONTENT = 0x2;
}
"@

$h = [IntPtr][Convert]::ToInt64($Hwnd, 16)
if (-not [PW]::IsWindow($h)) { Write-Output "窗口不存在: $Hwnd"; exit 1 }

$r = New-Object PW+RECT
[PW]::GetWindowRect($h, [ref]$r) | Out-Null
$w = $r.Right - $r.Left
$hgt = $r.Bottom - $r.Top
if ($w -le 0 -or $hgt -le 0) { Write-Output "窗口尺寸无效: ${w}x${hgt}"; exit 1 }

$bmp = New-Object System.Drawing.Bitmap($w, $hgt)
$g = [System.Drawing.Graphics]::FromImage($bmp)
$hdc = $g.GetHdc()

# 先试 PW_RENDERFULLCONTENT（WPF/DirectX 内容需要这个）
$ok = [PW]::PrintWindow($h, $hdc, ([PW]::PW_CLIENTONLY -bor [PW]::PW_RENDERFULLCONTENT))
if (-not $ok) {
  $ok = [PW]::PrintWindow($h, $hdc, [PW]::PW_RENDERFULLCONTENT)
}
if (-not $ok) {
  $ok = [PW]::PrintWindow($h, $hdc, 0)
}

$g.ReleaseHdc($hdc)
$g.Dispose()

$dir = Split-Path -Parent $Out
if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
$bmp.Save($Out, [System.Drawing.Imaging.ImageFormat]::Png)
$bmp.Dispose()

Write-Output ("saved $Out ${w}x${hgt} printwindow=" + $ok)
