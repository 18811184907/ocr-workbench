# 生成离线便携包：程序文件 + 旧便携包中的 Python 3.8 嵌入式运行时。
# 用法：powershell -ExecutionPolicy Bypass -File build-portable.ps1
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$source = Join-Path (Split-Path $root -Parent) 'OCR-Windows-Portable.zip'
$stage = Join-Path $root 'dist\OCR-Workbench'
$zip = Join-Path $root 'dist\OCR-Workbench-Portable.zip'
if (-not (Test-Path $source)) { throw "未找到运行时来源：$source" }
if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
New-Item -ItemType Directory -Force $stage | Out-Null

$tmp = Join-Path $root 'dist\_runtime'
if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
Expand-Archive $source $tmp
Move-Item (Join-Path $tmp 'runtime') (Join-Path $stage 'runtime')
Remove-Item -Recurse -Force $tmp

Copy-Item -Recurse (Join-Path $root 'server') $stage -Exclude '__pycache__'
Remove-Item -Recurse -Force (Join-Path $stage 'server\tests')
Copy-Item -Recurse (Join-Path $root 'web') $stage
Remove-Item -Recurse -Force (Join-Path $stage 'web\tests')
Copy-Item (Join-Path $root 'start.cmd'), (Join-Path $root 'start-mock.cmd'), `
          (Join-Path $root 'config.example.json'), (Join-Path $root 'README.md'), (Join-Path $root 'VERSION') $stage
# 服务器拆分 PDF 的可选组件（pypdfium2、Pillow），解压到 lib\；缺失时退回浏览器拆页。
$wheels = Join-Path (Split-Path $root -Parent) 'runtime-wheels\win32-cp38'
$found = @(Get-ChildItem $wheels -Filter '*.whl' -ErrorAction SilentlyContinue)
if ($found.Count -gt 0) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $lib = Join-Path $stage 'lib'
    New-Item -ItemType Directory -Force $lib | Out-Null
    foreach ($wheel in $found) {
        if ($wheel.Name -notmatch '-(cp38|py3)-[^-]+-win32\.whl$') { throw "wheel 与 32 位 Python 3.8 不匹配：$($wheel.Name)" }
        [System.IO.Compression.ZipFile]::ExtractToDirectory($wheel.FullName, $lib)
    }
    Write-Output "已加入 PDF 组件：$($found.Count) 个 wheel"
} else {
    Write-Warning "未找到 $wheels，便携包不含 PDF 组件，PDF 将由浏览器拆页。"
}
Get-ChildItem $stage -Recurse -Directory -Force | Where-Object { $_.Name -in '__pycache__', '.codex' } | Remove-Item -Recurse -Force

if (Test-Path $zip) { Remove-Item -Force $zip }
Compress-Archive -Path (Join-Path $stage '*') -DestinationPath $zip
Write-Output "已生成：$zip"
