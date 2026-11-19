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
Get-ChildItem $stage -Recurse -Directory -Force | Where-Object { $_.Name -in '__pycache__', '.codex' } | Remove-Item -Recurse -Force

if (Test-Path $zip) { Remove-Item -Force $zip }
Compress-Archive -Path (Join-Path $stage '*') -DestinationPath $zip
Write-Output "已生成：$zip"
