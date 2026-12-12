# me-translate installer: creates .venv and installs CPU PyTorch + dependencies.
# Everything (venv, pip cache, temp files) stays inside this folder, off drive C:.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

$env:PIP_CACHE_DIR = Join-Path $Root ".pip-cache"
$env:TMP = Join-Path $Root ".tmp"
$env:TEMP = $env:TMP
New-Item -ItemType Directory -Force -Path $env:TMP | Out-Null

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    python -m venv .venv
}
$Py = ".venv\Scripts\python.exe"

& $Py -m pip install --upgrade pip -q
& $Py -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu
if ($LASTEXITCODE -ne 0) { throw "PyTorch install failed" }
& $Py -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Dependency install failed" }

Remove-Item -Recurse -Force $env:PIP_CACHE_DIR, $env:TMP -ErrorAction SilentlyContinue
Write-Host "me-translate: install OK" -ForegroundColor Green
