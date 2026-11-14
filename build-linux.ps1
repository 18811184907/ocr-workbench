param(
    [Alias('with-python')][string]$WithPython,
    [ValidateSet('x86_64', 'aarch64')][string]$Arch = 'x86_64'
)
$ErrorActionPreference = 'Stop'
# 本地生成压缩包，不下载运行时，不执行安装。
$arguments = @((Join-Path $PSScriptRoot 'deploy/package.py'))
$arguments += @('--arch', $Arch)
if ($WithPython) { $arguments += @('--with-python', $WithPython) }
& python @arguments
if ($LASTEXITCODE -ne 0) { throw 'Linux 离线包生成失败' }
