param(
    [string]$Version = "1.0.0"
)

$ErrorActionPreference = "Stop"
$RepoRoot = $PSScriptRoot
Push-Location $RepoRoot

try {
    $VenvDir = Join-Path $RepoRoot ".venv"
    $VenvPy = Join-Path $VenvDir "Scripts\python.exe"
    $VenvPyi = Join-Path $VenvDir "Scripts\pyinstaller.exe"

    if (-not (Test-Path $VenvPy)) {
        Write-Host "[1/4] Creating isolated build venv..." -ForegroundColor Cyan
        python.exe -m venv $VenvDir
    }

    if (-not (Test-Path $VenvPyi)) {
        Write-Host "[2/4] Installing PyInstaller into isolated .venv..." -ForegroundColor Cyan
        & $VenvPy -m pip install --upgrade pip pyinstaller
        if ($LASTEXITCODE -ne 0) { throw "pip install pyinstaller failed" }
    }

    Write-Host "[3/4] Building standalone single-file Sync-StarStrings.exe (v$Version)..." -ForegroundColor Yellow
    & $VenvPyi --noconfirm --clean --onefile `
        --name "Sync-StarStrings" `
        "starstrings_sync\__main__.py"
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

    & ".\dist\Sync-StarStrings.exe" --version
    if ($LASTEXITCODE -ne 0) { throw "Built Sync-StarStrings.exe failed smoke check" }

    Write-Host "[4/4] Packaging StarStrings-Sync-Windows-x64.zip + SHA256SUMS.txt..." -ForegroundColor Yellow
    $PkgDir = Join-Path $RepoRoot "dist\release_pkg"
    if (Test-Path $PkgDir) { Remove-Item $PkgDir -Recurse -Force }
    New-Item -ItemType Directory -Path $PkgDir -Force | Out-Null

    Copy-Item "dist\Sync-StarStrings.exe" $PkgDir
    Copy-Item "config.toml" $PkgDir
    Copy-Item "README.md" $PkgDir
    Copy-Item "LICENSE" $PkgDir

    $ZipOut = Join-Path $RepoRoot "dist\StarStrings-Sync-Windows-x64.zip"
    if (Test-Path $ZipOut) { Remove-Item $ZipOut -Force }
    Compress-Archive -Path "$PkgDir\*" -DestinationPath $ZipOut -Force

    $zipHash = (Get-FileHash $ZipOut -Algorithm SHA256).Hash.ToLowerInvariant()
    $exeHash = (Get-FileHash "dist\Sync-StarStrings.exe" -Algorithm SHA256).Hash.ToLowerInvariant()
    $SumsOut = Join-Path $RepoRoot "dist\SHA256SUMS.txt"
    @(
        "$zipHash  StarStrings-Sync-Windows-x64.zip",
        "$exeHash  Sync-StarStrings.exe"
    ) | Set-Content -Path $SumsOut -Encoding UTF8

    Write-Host "`n[OK] Built release artifacts in dist\:" -ForegroundColor Green
    Get-Content $SumsOut
}
finally {
    Pop-Location
}
