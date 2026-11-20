# 探测 Windows 侧环境（只读，不改动系统）
# 用法： powershell -ExecutionPolicy Bypass -File scripts\probe_env.ps1
$ErrorActionPreference = 'SilentlyContinue'

function Probe-Cmd($name) {
    $c = Get-Command $name -ErrorAction SilentlyContinue
    if ($c) { "$name    $($c.Source)" } else { "$name    MISSING" }
}

Write-Output '=== host ==='
"os            $([System.Environment]::OSVersion.VersionString)"
"arch          $env:PROCESSOR_ARCHITECTURE"
"powershell    $($PSVersionTable.PSVersion)"

Write-Output ''
Write-Output '=== toolchain (PATH lookup) ==='
@('python', 'python3', 'pip', 'uv', 'git', 'make', 'gmake', 'gcc', 'g++', 'clang',
  'verilator', 'iverilog', 'yosys', 'gtkwave', 'docker', 'wsl') | ForEach-Object { Probe-Cmd $_ }

Write-Output ''
Write-Output '=== python detail ==='
$py = Get-Command python -ErrorAction SilentlyContinue
if ($py) { "resolved      $($py.Source)" }
$condaPy = 'C:\ProgramData\miniconda3\python.exe'
if (Test-Path $condaPy) {
    $v = & $condaPy -c "import sys;print(sys.version.split()[0])" 2>$null
    "miniconda     $condaPy -> Python $v"
    "miniconda pip     $(& $condaPy -m pip --version 2>$null)"
} else { 'miniconda     MISSING' }
if (Get-Command uv -ErrorAction SilentlyContinue) { "uv version    $(uv --version 2>$null)" }

Write-Output ''
Write-Output '=== MSVC ==='
$vswhere = 'C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe'
if (Test-Path $vswhere) { & $vswhere -latest -property displayName 2>$null } else { 'vswhere      MISSING' }
if (Test-Path 'C:\Program Files\Microsoft Visual Studio') { 'vs dir        EXISTS' } else { 'vs dir        MISSING' }

Write-Output ''
Write-Output '=== docker ==='
if (Get-Command docker -ErrorAction SilentlyContinue) {
    "cli           $(docker --version 2>$null)"
    $server = docker info --format '{{.ServerVersion}}' 2>$null
    if ($LASTEXITCODE -eq 0 -and $server) { "daemon        RUNNING ($server)" } else { 'daemon        NOT_RUNNING' }
} else { 'docker        MISSING' }

Write-Output ''
Write-Output '=== LLM env (presence only, values never printed) ==='
@('LLM_MODE', 'LLM_BASE_URL', 'LLM_API_KEY', 'LLM_MODEL',
  'OPENAI_API_KEY', 'OPENAI_BASE_URL', 'ANTHROPIC_API_KEY', 'DASHSCOPE_API_KEY') | ForEach-Object {
    $v = [Environment]::GetEnvironmentVariable($_, 'Process')
    if ([string]::IsNullOrEmpty($v)) { "$_    NOT_SET" } else { "$_    SET" }
}

Write-Output ''
Write-Output '=== WSL distros ==='
if (Get-Command wsl -ErrorAction SilentlyContinue) { wsl -l -v 2>$null } else { 'wsl MISSING' }

Write-Output ''
Write-Output '=== conclusion hint ==='
'Verilator 需要 MSVC/MinGW 或 WSL；本脚本只探测，不做安装。'
