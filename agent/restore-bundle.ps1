$ErrorActionPreference = "Stop"

$partsDir = Join-Path $PSScriptRoot "bundle-parts"
$parts = @(Get-ChildItem -LiteralPath $partsDir -Filter "*.b64" -File | Sort-Object Name)

if ($parts.Count -ne 12) {
    throw "Expected 12 bundle parts in $partsDir; found $($parts.Count)."
}

$encoded = ($parts | ForEach-Object {
    [System.IO.File]::ReadAllText($_.FullName).Trim()
}) -join ""

if ($encoded.Length -ne 25636) {
    throw "Bundle size check failed: expected 25636 Base64 characters, got $($encoded.Length)."
}

$bytes = [Convert]::FromBase64String($encoded)
$archive = Join-Path $PSScriptRoot "visyst-phase2-agent.tar.gz"
[System.IO.File]::WriteAllBytes($archive, $bytes)

$expectedSha256 = "AEF18B1FA3D961EBFDEE4B674A2F140820558174187A73A481CCC78346CEBF05"
$actualSha256 = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash
if ($actualSha256 -ne $expectedSha256) {
    Remove-Item -LiteralPath $archive -Force
    throw "Archive SHA-256 mismatch. Expected $expectedSha256, got $actualSha256."
}

$runtime = Join-Path $PSScriptRoot "runtime"
New-Item -ItemType Directory -Force -Path $runtime | Out-Null
& tar.exe -tzf $archive | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "The restored tar.gz archive failed its integrity check."
}
& tar.exe -xzf $archive -C $runtime
if ($LASTEXITCODE -ne 0) {
    throw "Extraction failed."
}

Write-Host "Visyst Phase 2 source restored and SHA-256 verified." -ForegroundColor Green
Write-Host "Next: Set-Location '$runtime' and follow README.md."
