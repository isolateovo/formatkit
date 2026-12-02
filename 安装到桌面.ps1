$ErrorActionPreference = "Stop"

$source = $PSScriptRoot
$target = Join-Path $env:LOCALAPPDATA "Programs\FormatKit"
$exe = Join-Path $source "FormatKit.exe"

if (-not (Test-Path -LiteralPath $exe)) {
  if (Test-Path -LiteralPath (Join-Path $source "启动_FormatKit.cmd")) {
    $exe = Join-Path $source "启动_FormatKit.cmd"
  }
  else {
    throw "当前目录里没有找到 FormatKit.exe，请在解压后的完整文件夹里运行。"
  }
}

Write-Host "安装位置：$target"
if (Test-Path -LiteralPath $target) {
  $answer = Read-Host "已经安装过，覆盖更新吗？(Y/n)"
  if ($answer -and $answer.Trim().ToLower() -eq "n") {
    Write-Host "已取消。"
    exit 0
  }
  Remove-Item -LiteralPath $target -Recurse -Force
}

New-Item -ItemType Directory -Path $target -Force | Out-Null
Write-Host "正在复制文件（体积较大，请稍候）…"
robocopy $source $target /E /NFL /NDL /NJH /NJS /NP `
  /XD "FormatKit_输出" "tests" "tools" "release" ".git" "__pycache__" `
  "dist-lite" "dist-full" "dist-lite-build" "dist-full-build" | Out-Null
if ($LASTEXITCODE -gt 7) {
  throw "复制失败（robocopy exit $LASTEXITCODE）"
}

$installedExe = Join-Path $target "FormatKit.exe"
if (-not (Test-Path -LiteralPath $installedExe)) {
  $installedExe = Join-Path $target "启动_FormatKit.cmd"
}

function New-Shortcut {
  param([string]$Path)
  $shell = New-Object -ComObject WScript.Shell
  $shortcut = $shell.CreateShortcut($Path)
  $shortcut.TargetPath = $installedExe
  $shortcut.WorkingDirectory = $target
  $icon = Join-Path $target "_internal\web\FormatKit.ico"
  if (Test-Path -LiteralPath $icon) {
    $shortcut.IconLocation = "$icon,0"
  }
  else {
    $shortcut.IconLocation = "$installedExe,0"
  }
  $shortcut.Description = "FormatKit 本地格式转换"
  $shortcut.Save()
}

$desktop = [Environment]::GetFolderPath("Desktop")
New-Shortcut -Path (Join-Path $desktop "FormatKit.lnk")

$startMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
if (Test-Path -LiteralPath $startMenu) {
  New-Shortcut -Path (Join-Path $startMenu "FormatKit.lnk")
}

Write-Host ""
Write-Host "安装完成，桌面上已有 FormatKit 快捷方式。"
Write-Host "以后从桌面图标打开即可；卸载就删掉 $target 和桌面快捷方式。"