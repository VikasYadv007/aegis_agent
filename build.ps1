param([string]$SigningThumbprint = '', [string]$TimestampServer = '')
$ErrorActionPreference = 'Stop'
function Set-AegisSignature([string]$Path) {
    if (-not $SigningThumbprint) { return }
    if ($SigningThumbprint -notmatch '^[a-fA-F0-9]{40}$' -or $TimestampServer -notmatch '^https://') {
        throw 'Provide a current-user signing certificate thumbprint and HTTPS timestamp service.'
    }
    $cert = Get-Item -LiteralPath "Cert:\CurrentUser\My\$SigningThumbprint"
    $signature = Set-AuthenticodeSignature -FilePath $Path -Certificate $cert -HashAlgorithm SHA256 -TimestampServer $TimestampServer
    if ($signature.Status -ne 'Valid' -or -not $signature.TimeStamperCertificate) { throw "Signing or timestamp failed for $Path" }
}
Set-Location -LiteralPath $PSScriptRoot
$release = 'dist\v2.6'
New-Item -ItemType Directory -Path 'build' -Force | Out-Null
$env:AEGIS_DATA_DIR = Join-Path $PSScriptRoot 'build\test-settings'
$wix = 'build\wix-3.14.1.zip'
if (-not (Test-Path -LiteralPath $wix)) {
    Invoke-WebRequest -UseBasicParsing -Uri 'https://api.nuget.org/v3-flatcontainer/wix/3.14.1/wix.3.14.1.nupkg' -OutFile $wix
}
if ((Get-FileHash -LiteralPath $wix).Hash -ne '15D50463C73DCE31FBEA5440AC33AF47E92D54D4188166D207E9E39577B8FE0F') {
    throw 'WiX package checksum mismatch.'
}
if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Python virtual environment creation failed.' }
}
& .\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
& .\.venv\Scripts\python.exe -m zipfile -e $wix build\wix
if ($LASTEXITCODE -ne 0) { throw 'WiX extraction failed.' }
& .\.venv\Scripts\python.exe -m unittest discover -s tests -v
if ($LASTEXITCODE -ne 0) { throw 'Safety checks failed.' }
& .\.venv\Scripts\python.exe -m PyInstaller --noconfirm --distpath $release Aegis.spec
if ($LASTEXITCODE -ne 0) { throw 'Executable build failed.' }
Set-AegisSignature "$release\Aegis\Aegis.exe"
Copy-Item -LiteralPath Install-Shortcuts.ps1, Install-Shortcuts.cmd, README.md, LOGIC_REVIEW.md -Destination "$release\Aegis"
$outputPath = Join-Path $PSScriptRoot 'build\smoke-result.json'
Remove-Item -LiteralPath $outputPath -ErrorAction SilentlyContinue
$process = Start-Process -FilePath "$PSScriptRoot\$release\Aegis\Aegis.exe" -ArgumentList @('--smoke-test', ('"' + $outputPath + '"')) -WindowStyle Hidden -Wait -PassThru
if ($process.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $outputPath)) { throw 'Packaged smoke test failed.' }
$smokeResult = Get-Content -LiteralPath $outputPath -Raw | ConvertFrom-Json
if (-not $smokeResult.passed) { throw 'Packaged workflow verification failed.' }
Write-Host "Packaged workflow checks passed ($($smokeResult.checks.Count))."
& .\.venv\Scripts\python.exe package_release.py $release
if ($LASTEXITCODE -ne 0) { throw 'Portable ZIP verification failed.' }
& .\.venv\Scripts\python.exe installer.py $release
if ($LASTEXITCODE -ne 0) { throw 'MSI verification failed.' }
Set-AegisSignature "$release\Aegis-Setup-x64.msi"
$entries = foreach ($name in @('Aegis-Setup-x64.msi','Aegis-Windows-x64.zip','Aegis\Aegis.exe')) {
    "$((Get-FileHash -LiteralPath "$release\$name").Hash)  $name"
}
$entries | Set-Content -LiteralPath "$release\SHA256SUMS.txt" -Encoding ASCII
