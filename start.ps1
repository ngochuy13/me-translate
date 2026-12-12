# Start me-translate (opens http://127.0.0.1:8790 in the browser).
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
if (-not (Test-Path ".venv\Scripts\python.exe")) { & "$Root\install.ps1" }
& ".venv\Scripts\python.exe" app.py
