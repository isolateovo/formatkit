param(
  [string]$ReleaseDir = ""
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
if (-not $ReleaseDir) {
  $ReleaseDir = Join-Path $root "release"
}
New-Item -ItemType Directory -Path $ReleaseDir -Force | Out-Null

function Find-First {
  param([string[]]$Candidates)
  return $Candidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
}

function New-Zip {
  param([string]$Source, [string]$Destination)
  if (Test-Path -LiteralPath $Destination) { Remove-Item -LiteralPath $Destination -Force }
  $sevenZip = "C:\Program Files\7-Zip\7z.exe"
  if (Test-Path -LiteralPath $sevenZip) {
    & $sevenZip a -tzip -mx=5 -bso0 -bsp0 $Destination $Source | Out-Null
  }
  elseif (Get-Command tar.exe -ErrorAction SilentlyContinue) {
    & tar.exe -a -c -f $Destination -C (Split-Path -Parent $Source) (Split-Path -Leaf $Source)
  }
  else {
    Compress-Archive -LiteralPath $Source -DestinationPath $Destination -CompressionLevel Optimal
  }
}

$loSource = $env:FORMATKIT_LIBREOFFICE_DIR
if (-not $loSource) {
  $loSource = Find-First @(
    "C:\Program Files\LibreOffice",
    "C:\Program Files (x86)\LibreOffice",
    (Join-Path $env:LOCALAPPDATA "Programs\LibreOffice")
  )
}
if (-not $loSource) {
  throw "没有找到 LibreOffice。设置 FORMATKIT_LIBREOFFICE_DIR 或先安装它。"
}

$staging = Join-Path $env:TEMP ("formatkit-pack-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $staging -Force | Out-Null
try {
  $loStage = Join-Path $staging "LibreOffice"
  New-Item -ItemType Directory -Path $loStage -Force | Out-Null
  foreach ($part in @("program", "share", "presets")) {
    robocopy (Join-Path $loSource $part) (Join-Path $loStage $part) /E /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -gt 7) { throw "复制 LibreOffice $part 失败（robocopy $LASTEXITCODE）" }
  }
  $programDir = Join-Path $loStage "program"
  foreach ($dll in @("msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "vcruntime140.dll", "vcruntime140_1.dll")) {
    $source = Join-Path $env:SystemRoot "System32\$dll"
    if (Test-Path -LiteralPath $source) {
      Copy-Item -LiteralPath $source -Destination $programDir -Force
    }
  }
  foreach ($name in @("CREDITS.fodt", "LICENSE.html", "license.txt", "NOTICE", "update-settings.ini")) {
    $source = Join-Path $loSource $name
    if (Test-Path -LiteralPath $source) {
      Copy-Item -LiteralPath $source -Destination $loStage -Force
    }
  }
  if (-not (Test-Path -LiteralPath (Join-Path $programDir "soffice.exe"))) {
    throw "LibreOffice 压缩包缺少 soffice.exe"
  }
  $loInfo = (Get-Item -LiteralPath (Join-Path $programDir "soffice.exe")).VersionInfo
  @(
    "LibreOffice engine"
    "ProductVersion: $($loInfo.ProductVersion)"
    "FileVersion:    $($loInfo.FileVersion)"
    "BuiltAt:        $((Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))"
  ) | Set-Content -LiteralPath (Join-Path $loStage "VERSION.txt") -Encoding UTF8
  $loZip = Join-Path $ReleaseDir "engines-libreoffice-win64.zip"
  New-Zip -Source $loStage -Destination $loZip
  Write-Host ("LibreOffice 引擎包：{0}（{1} MB）" -f $loZip, [math]::Round((Get-Item $loZip).Length / 1MB, 1))
}
finally {
  Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue
}

$pandocSource = $env:FORMATKIT_PANDOC_DIR
if (-not $pandocSource) {
  $pandocSource = Find-First @(
    (Join-Path $env:LOCALAPPDATA "Pandoc"),
    "C:\Program Files\Pandoc"
  )
}
if (-not $pandocSource) {
  throw "没有找到 Pandoc。设置 FORMATKIT_PANDOC_DIR 或先安装它。"
}

$staging2 = Join-Path $env:TEMP ("formatkit-pandoc-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path (Join-Path $staging2 "Pandoc") -Force | Out-Null
try {
  Copy-Item -LiteralPath (Join-Path $pandocSource "pandoc.exe") -Destination (Join-Path $staging2 "Pandoc") -Force
  foreach ($name in @("COPYING.rtf", "COPYRIGHT.txt")) {
    $file = Join-Path $pandocSource $name
    if (Test-Path -LiteralPath $file) {
      Copy-Item -LiteralPath $file -Destination (Join-Path $staging2 "Pandoc") -Force
    }
  }
  $pandocInfo = (Get-Item -LiteralPath (Join-Path $staging2 "Pandoc\pandoc.exe")).VersionInfo
  @(
    "Pandoc engine"
    "ProductVersion: $($pandocInfo.ProductVersion)"
    "FileVersion:    $($pandocInfo.FileVersion)"
    "VersionLine:    $((& (Join-Path $staging2 "Pandoc\pandoc.exe") --version 2>$null | Select-Object -First 1))"
    "BuiltAt:        $((Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))"
  ) | Set-Content -LiteralPath (Join-Path $staging2 "Pandoc\VERSION.txt") -Encoding UTF8
  $pandocZip = Join-Path $ReleaseDir "engines-pandoc-win64.zip"
  New-Zip -Source (Join-Path $staging2 "Pandoc") -Destination $pandocZip
  Write-Host ("Pandoc 引擎包：{0}（{1} MB）" -f $pandocZip, [math]::Round((Get-Item $pandocZip).Length / 1MB, 1))
}
finally {
  Remove-Item -LiteralPath $staging2 -Recurse -Force -ErrorAction SilentlyContinue
}

Get-ChildItem -LiteralPath $ReleaseDir -Filter "engines-*.zip" | ForEach-Object {
  "{0}  {1}" -f (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLower(), $_.Name
} | Set-Content -LiteralPath (Join-Path $ReleaseDir "SHA256SUMS-engines.txt") -Encoding ASCII
Write-Host "引擎包构建完成。"