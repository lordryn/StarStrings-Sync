param(
    [string]$Version = "1.0.0",
    [string]$PythonEmbedVersion = "3.14.7"
)

$ErrorActionPreference = "Stop"
$RepoRoot = $PSScriptRoot
Push-Location $RepoRoot

try {
    $DistDir = Join-Path $RepoRoot "dist"
    $CacheEmbedZip = Join-Path $DistDir "python-$PythonEmbedVersion-embed-amd64.zip"
    $PkgRoot = Join-Path $DistDir "StarStrings-Sync"
    $RuntimeDir = Join-Path $PkgRoot "runtime"

    New-Item -ItemType Directory -Path $DistDir -Force | Out-Null

    $EmbedUrl = "https://www.python.org/ftp/python/$PythonEmbedVersion/python-$PythonEmbedVersion-embed-amd64.zip"
    if (-not (Test-Path $CacheEmbedZip)) {
        Write-Host "[1/4] Downloading official PSF-signed Python $PythonEmbedVersion embeddable runtime..." -ForegroundColor Cyan
        & curl.exe -fsSL $EmbedUrl -o $CacheEmbedZip
        if ($LASTEXITCODE -ne 0) { throw "Failed downloading $EmbedUrl" }
    } else {
        Write-Host "[1/4] Using cached official Python $PythonEmbedVersion embeddable runtime..." -ForegroundColor Cyan
    }

    Write-Host "[2/4] Assembling portable StarStrings-Sync package..." -ForegroundColor Yellow
    if (Test-Path $PkgRoot) { Remove-Item $PkgRoot -Recurse -Force }
    New-Item -ItemType Directory -Path $RuntimeDir -Force | Out-Null

    Expand-Archive -Path $CacheEmbedZip -DestinationPath $RuntimeDir -Force

    # Verify PSF Authenticode signature on runtime\python.exe
    $sig = Get-AuthenticodeSignature (Join-Path $RuntimeDir "python.exe")
    if ($sig.Status -ne "Valid") {
        throw "Authenticode signature check failed on runtime\python.exe: $($sig.Status)"
    }
    Write-Host "      Verified Authenticode signature on runtime\python.exe: $($sig.Status)" -ForegroundColor Green

    # Configure python314._pth so runtime\python.exe imports parent starstrings_sync package cleanly in isolation
    $pthFile = Get-ChildItem -Path $RuntimeDir -Filter "python*._pth" | Select-Object -First 1
    if (-not $pthFile) { throw "Could not find python*._pth in $RuntimeDir" }
    $pthLines = Get-Content $pthFile.FullName | Where-Object { $_ -notmatch "^\s*#" }
    $newPth = @($pthLines) + @("..")
    $newPth | Set-Content -Path $pthFile.FullName -Encoding ASCII

    # Copy application package and user-facing launchers/docs
    Copy-Item -Path "starstrings_sync" -Destination (Join-Path $PkgRoot "starstrings_sync") -Recurse -Force
    Get-ChildItem -Path (Join-Path $PkgRoot "starstrings_sync") -Recurse -Include "__pycache__","*.pyc" | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

    Copy-Item "Sync-StarStrings.cmd" $PkgRoot
    Copy-Item "Uninstall-StarStrings.cmd" $PkgRoot
    Copy-Item "config.toml" $PkgRoot
    Copy-Item "README.md" $PkgRoot
    Copy-Item "LICENSE" $PkgRoot

    Write-Host "[3/4] Smoke-testing portable package..." -ForegroundColor Yellow
    & (Join-Path $PkgRoot "Sync-StarStrings.cmd") --version
    if ($LASTEXITCODE -ne 0) { throw "Portable Sync-StarStrings.cmd failed --version check" }

    Write-Host "[4/4] Creating StarStrings-Sync-Windows-x64.zip + SHA256SUMS.txt..." -ForegroundColor Yellow
    $ZipOut = Join-Path $DistDir "StarStrings-Sync-Windows-x64.zip"
    if (Test-Path $ZipOut) { Remove-Item $ZipOut -Force }
    Compress-Archive -Path $PkgRoot -DestinationPath $ZipOut -Force

    $zipHash = (Get-FileHash $ZipOut -Algorithm SHA256).Hash.ToLowerInvariant()
    $SumsOut = Join-Path $DistDir "SHA256SUMS.txt"
    "$zipHash  StarStrings-Sync-Windows-x64.zip" | Set-Content -Path $SumsOut -Encoding UTF8

    Write-Host "`n[OK] Built signed portable release in dist\:" -ForegroundColor Green
    Get-Content $SumsOut
}
finally {
    Pop-Location
}
