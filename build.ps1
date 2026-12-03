param(
  [ValidateSet("full", "lite")][string]$Mode = "full",
  [string]$Repo = "",
  [string]$Version = "0.2.1",
  [string]$DistDir = "dist",
  [switch]$SkipPip,
  [switch]$NoZip,
  [switch]$AllowNoRepo
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# GitHub Actions 控制台不是 UTF-8；子 Python 打印中文会直接 UnicodeEncodeError
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"

if (-not $Repo -and -not $AllowNoRepo) {
  throw "发布包必须带 -Repo <owner/repo>：config.json 里的 repo 为空时，一键安装引擎会直接失败。本地测试请显式加 -AllowNoRepo。"
}

# 优先用 py launcher（本机常见），没有就退回 PATH 里的 python（CI 环境）
$pyExe = "python"
$pyPre = @()
if (Get-Command py -ErrorAction SilentlyContinue) {
  # launcher 存在不代表注册了 3.12（Actions 的 setup-python 就常见），先试一次
  & py -3.12 -c "import sys" 2>$null | Out-Null
  if ($LASTEXITCODE -eq 0) {
    $pyExe = "py"
    $pyPre = @("-3.12")
  }
}

$releaseDir = Join-Path $PSScriptRoot "release"
New-Item -ItemType Directory -Path $releaseDir -Force | Out-Null

if (-not $SkipPip) {
  & $pyExe @pyPre -m pip install --disable-pip-version-check -r requirements.txt
  & $pyExe @pyPre -m pip install --disable-pip-version-check -r requirements-build.txt
}

& $pyExe @pyPre tools\check_deps.py
if ($LASTEXITCODE -ne 0) {
  throw "打包依赖不完整：先执行 python -m pip install -r requirements.txt（或用不带 -SkipPip 的构建）"
}

if (Test-Path -LiteralPath (Join-Path $PSScriptRoot "build")) {
  Remove-Item -LiteralPath (Join-Path $PSScriptRoot "build") -Recurse -Force
}
$distRoot = Join-Path $PSScriptRoot $DistDir
if (Test-Path -LiteralPath $distRoot) {
  Remove-Item -LiteralPath $distRoot -Recurse -Force -ErrorAction Stop
}
$workRoot = Join-Path $PSScriptRoot "$DistDir-build"
if (Test-Path -LiteralPath $workRoot) {
  Remove-Item -LiteralPath $workRoot -Recurse -Force -ErrorAction SilentlyContinue
}

& $pyExe @pyPre -m PyInstaller `
  --noconfirm `
  --clean `
  --windowed `
  --onedir `
  --name FormatKit `
  --distpath $distRoot `
  --workpath $workRoot `
  --specpath $workRoot `
  --icon "$PSScriptRoot\web\FormatKit.ico" `
  --add-data "$PSScriptRoot\web;web" `
  --hidden-import fitz `
  --hidden-import pymupdf `
  --hidden-import pymupdf4llm `
  --hidden-import openpyxl `
  --hidden-import mammoth `
  --hidden-import markdownify `
  --hidden-import markdown `
  --hidden-import bs4 `
  --hidden-import docx `
  --hidden-import win32com.client `
  --hidden-import win32process `
  --hidden-import pythoncom `
  --hidden-import fontTools `
  --hidden-import fontTools.subset `
  --hidden-import fontTools.ttLib `
  --collect-submodules fontTools.ttLib.tables `
  --exclude-module tkinter `
  --exclude-module matplotlib `
  --exclude-module scipy `
  --exclude-module onnxruntime `
  --exclude-module onnx `
  --exclude-module pymupdf_layout `
  --collect-all pdf2docx `
  run.py

$package = Join-Path $distRoot "FormatKit"
if (-not (Test-Path -LiteralPath $package)) {
  throw "PyInstaller 没有生成输出目录"
}

# 说明文档与许可证一起进包，用户解压后能直接看懂用法。
$docFiles = Get-ChildItem -LiteralPath $PSScriptRoot -Filter "*.txt" |
  Where-Object { $_.Name -notlike "requirements*" }
foreach ($docFile in $docFiles) {
  Copy-Item -LiteralPath $docFile.FullName -Destination $package -Force
}
foreach ($extra in @("LICENSE", "README.md", "CHANGELOG.md", "启动_FormatKit.cmd", "安装到桌面.cmd", "安装到桌面.ps1")) {
  $source = Join-Path $PSScriptRoot $extra
  if (Test-Path -LiteralPath $source) {
    Copy-Item -LiteralPath $source -Destination $package -Force
  }
}

# 把引擎包的哈希写进 config：下载时优先用包内校验值，减少对同一网络源的依赖
$engineHashes = [ordered]@{}
$sumsFile = Join-Path $releaseDir "SHA256SUMS-engines.txt"
if (Test-Path -LiteralPath $sumsFile) {
  foreach ($line in Get-Content -LiteralPath $sumsFile -Encoding ASCII) {
    $trimmed = $line.Trim()
    if ($trimmed -match '^([0-9a-fA-F]{64})\s+(\S+)$') {
      $engineHashes[$matches[2]] = $matches[1].ToLower()
    }
  }
}

# 更新源配置（发布后在这里找到 GitHub Release 下载地址）
$config = [ordered]@{
  name         = "FormatKit"
  version      = $Version
  mode         = $Mode
  repo         = $Repo
  built_at     = (Get-Date).ToString("yyyy-MM-ddTHH:mm:ssK")
  engines_sha256 = $engineHashes
} | ConvertTo-Json -Depth 4
$configPath = Join-Path $package "FormatKit.config.json"
[System.IO.File]::WriteAllText($configPath, $config, (New-Object System.Text.UTF8Encoding($false)))

$engineRoot = Join-Path $package "engines"
New-Item -ItemType Directory -Path $engineRoot -Force | Out-Null

function Copy-EnginePart {
  param([string]$Source, [string]$Destination, [string[]]$Parts)
  foreach ($part in $Parts) {
    $sourcePart = Join-Path $Source $part
    if (-not (Test-Path -LiteralPath $sourcePart)) {
      throw "引擎目录缺少 $sourcePart"
    }
    $destinationPart = Join-Path $Destination $part
    robocopy $sourcePart $destinationPart /E /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -gt 7) {
      throw "复制 $part 失败（robocopy exit $LASTEXITCODE）"
    }
  }
}

if ($Mode -eq "full") {
  $loSource = $env:FORMATKIT_LIBREOFFICE_DIR
  if (-not $loSource) {
    $loCandidates = @(
      "C:\Program Files\LibreOffice",
      "C:\Program Files (x86)\LibreOffice",
      (Join-Path $env:LOCALAPPDATA "Programs\LibreOffice")
    )
    $loSource = $loCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
  }
  if (-not $loSource) {
    throw "没有找到 LibreOffice。设置 FORMATKIT_LIBREOFFICE_DIR，或改用 -Mode lite。"
  }

  $loDestination = Join-Path $engineRoot "LibreOffice"
  New-Item -ItemType Directory -Path $loDestination -Force | Out-Null
  Copy-EnginePart -Source $loSource -Destination $loDestination -Parts @("program", "share", "presets")

  $vcRuntimeDlls = @(
    "msvcp140.dll",
    "msvcp140_1.dll",
    "msvcp140_2.dll",
    "vcruntime140.dll",
    "vcruntime140_1.dll"
  )
  foreach ($name in $vcRuntimeDlls) {
    $runtimeSource = Join-Path $env:SystemRoot "System32\$name"
    if (-not (Test-Path -LiteralPath $runtimeSource)) {
      throw "构建机缺少 VC++ 运行库：$name"
    }
    Copy-Item -LiteralPath $runtimeSource -Destination (Join-Path $loDestination "program") -Force
  }
  foreach ($name in @("CREDITS.fodt", "LICENSE.html", "license.txt", "NOTICE", "update-settings.ini")) {
    $sourceFile = Join-Path $loSource $name
    if (Test-Path -LiteralPath $sourceFile) {
      Copy-Item -LiteralPath $sourceFile -Destination $loDestination -Force
    }
  }

  $loInfo = (Get-Item -LiteralPath (Join-Path $loDestination "program\soffice.exe")).VersionInfo
  @(
    "LibreOffice engine"
    "ProductVersion: $($loInfo.ProductVersion)"
    "FileVersion:    $($loInfo.FileVersion)"
    "BuiltAt:        $((Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))"
  ) | Set-Content -LiteralPath (Join-Path $loDestination "VERSION.txt") -Encoding UTF8

  $pandocSource = $env:FORMATKIT_PANDOC_DIR
  if (-not $pandocSource) {
    $pandocCandidates = @(
      (Join-Path $env:LOCALAPPDATA "Pandoc"),
      "C:\Program Files\Pandoc"
    )
    $pandocSource = $pandocCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
  }
  if (-not $pandocSource) {
    throw "没有找到 Pandoc。设置 FORMATKIT_PANDOC_DIR，或改用 -Mode lite。"
  }

  $pandocDestination = Join-Path $engineRoot "Pandoc"
  New-Item -ItemType Directory -Path $pandocDestination -Force | Out-Null
  Copy-Item -LiteralPath (Join-Path $pandocSource "pandoc.exe") -Destination $pandocDestination -Force
  foreach ($name in @("COPYING.rtf", "COPYRIGHT.txt")) {
    $sourceFile = Join-Path $pandocSource $name
    if (Test-Path -LiteralPath $sourceFile) {
      Copy-Item -LiteralPath $sourceFile -Destination $pandocDestination -Force
    }
  }
  $pandocInfo = (Get-Item -LiteralPath (Join-Path $pandocDestination "pandoc.exe")).VersionInfo
  @(
    "Pandoc engine"
    "ProductVersion: $($pandocInfo.ProductVersion)"
    "FileVersion:    $($pandocInfo.FileVersion)"
    "VersionLine:    $((& (Join-Path $pandocDestination "pandoc.exe") --version 2>$null | Select-Object -First 1))"
    "BuiltAt:        $((Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))"
  ) | Set-Content -LiteralPath (Join-Path $pandocDestination "VERSION.txt") -Encoding UTF8
}
else {
  $note = @"
这个目录是增强引擎的安装位置。

精简包已经自带大部分能力（PDF→Word/Excel/Markdown、图片↔PDF、Office→PDF）。
缺失的是两类体积较大的能力：

  engines\LibreOffice  Office / ODF -> PDF（约 640 MB）
  engines\Pandoc       DOCX / Markdown / HTML 语义互转（约 230 MB）

打开 FormatKit，点右上角灰色的引擎标签，可以一键下载安装，或者导入
发布页里的 engines-*.zip。装完立刻生效，不用重启。
"@
  Set-Content -LiteralPath (Join-Path $engineRoot "引擎说明.txt") -Value $note -Encoding UTF8
}

# 精简体积：删掉用不到的模型/开发文件/视频编解码器，
# 不影响 PDF 与文档转换（layout 模型只有 pymupdf4llm 的 AI 排版路径会用）。
$trims = @(
  (Join-Path $package "_internal\pymupdf\layout"),
  (Join-Path $package "_internal\pymupdf\mupdf-devel"),
  (Join-Path $package "_internal\pymupdf_layout"),
  (Join-Path $package "_internal\onnxruntime")
)
foreach ($item in $trims) {
  if (Test-Path -LiteralPath $item) {
    Remove-Item -LiteralPath $item -Recurse -Force -ErrorAction SilentlyContinue
  }
}
Get-ChildItem -LiteralPath (Join-Path $package "_internal\cv2") -Filter "opencv_videoio_ffmpeg*.dll" -ErrorAction SilentlyContinue |
  Remove-Item -Force -ErrorAction SilentlyContinue

$totalMB = [math]::Round(((Get-ChildItem -LiteralPath $package -Recurse -File |
  Measure-Object -Property Length -Sum).Sum) / 1MB, 1)
Write-Host ("打包完成：{0}（{1} MB，{2} 模式）" -f $package, $totalMB, $Mode)

if ($NoZip) {
  return
}

$zipName = "FormatKit-$Version-$Mode-win64.zip"
$zipPath = Join-Path $releaseDir $zipName
if (Test-Path -LiteralPath $zipPath) { Remove-Item -LiteralPath $zipPath -Force }

$sevenZip = "C:\Program Files\7-Zip\7z.exe"
$pythonZip = Join-Path $PSScriptRoot "tools\make_zip.py"
if (Test-Path -LiteralPath $pythonZip) {
  # 用 Python zipfile 打包：中文文件名会带 UTF-8 标记，资源管理器解压不乱码。
  & $pyExe @pyPre $pythonZip (Join-Path $distRoot "FormatKit") $zipPath
  if ($LASTEXITCODE -ne 0) { throw "打包 zip 失败" }
}
elseif (Test-Path -LiteralPath $sevenZip) {
  & $sevenZip a -tzip -mx=5 -bso0 -bsp0 $zipPath (Join-Path $distRoot "FormatKit") | Out-Null
}
elseif (Get-Command tar.exe -ErrorAction SilentlyContinue) {
  & tar.exe -a -c -f $zipPath -C $distRoot "FormatKit"
}
else {
  Compress-Archive -Path (Join-Path $distRoot "FormatKit") -DestinationPath $zipPath -CompressionLevel Optimal
}

$hash = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash
$zipMB = [math]::Round((Get-Item -LiteralPath $zipPath).Length / 1MB, 1)
Set-Content -LiteralPath (Join-Path $releaseDir ("SHA256SUMS-{0}.txt" -f $Mode)) `
  -Value ("{0}  {1}" -f $hash.ToLower(), $zipName) -Encoding ASCII
Write-Host ("压缩包：{0}（{1} MB）" -f $zipPath, $zipMB)
Write-Host ("SHA256：{0}" -f $hash.ToLower())