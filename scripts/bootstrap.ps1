<#
.SYNOPSIS
  One-shot setup for AgniDrishti on Windows: venv, dependencies, optional pipeline, server.

.EXAMPLE
  .\scripts\bootstrap.ps1                       # install + start dashboard on :8000
  .\scripts\bootstrap.ps1 -Pipeline -SkipDownload
  .\scripts\bootstrap.ps1 -Dev -NoServer        # install test/lint extras, do not start
  .\scripts\bootstrap.ps1 -Port 8101
#>
param(
    [switch]$Pipeline,        # run scripts/run_pipeline.py before starting
    [switch]$SkipDownload,    # pass --skip-download to the pipeline
    [switch]$Dev,             # also install requirements-dev.txt (pytest, httpx, ruff)
    [switch]$NoServer,        # stop after installing (and the optional pipeline)
    [int]$Port = 8000,
    [string]$BindHost = "127.0.0.1",
    [string]$Python = "python"
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$venvPy = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    Write-Host "[bootstrap] creating .venv"
    & $Python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "venv creation failed" }
}
& $venvPy -m pip install --upgrade pip --quiet
& $venvPy -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
if ($Dev) {
    & $venvPy -m pip install -r requirements-dev.txt
    if ($LASTEXITCODE -ne 0) { throw "pip install (dev) failed" }
}

if (-not (Test-Path ".env")) {
    Write-Host "[bootstrap] no .env - live feed uses the keyless FIRMS CSVs; see TEAM_SETUP.md"
}

if ($Pipeline) {
    $pargs = @()
    if ($SkipDownload) { $pargs += "--skip-download" }
    & $venvPy scripts/run_pipeline.py @pargs
    if ($LASTEXITCODE -ne 0) { throw "pipeline failed (exit $LASTEXITCODE)" }
}

if ($NoServer) {
    Write-Host "[bootstrap] done. Start later with: .venv\Scripts\python -m uvicorn server.app:app --port $Port"
    exit 0
}

Write-Host "[bootstrap] starting http://${BindHost}:$Port  (Ctrl+C to stop)"
& $venvPy -m uvicorn server.app:app --host $BindHost --port $Port
exit $LASTEXITCODE
