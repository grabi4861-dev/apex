$ErrorActionPreference = "Stop"

$RootDir = (Resolve-Path "$PSScriptRoot\..\..").Path
$Version = (Get-Content "$RootDir\VERSION" -Raw).Trim()
$StageDir = "$RootDir\dist\win_stage"
$VenvDir = "$RootDir\.venv-win"

Write-Host "Building APEX Desktop $Version for Windows x64..."

if (Test-Path $StageDir) { Remove-Item -Recurse -Force $StageDir }
if (Test-Path "$RootDir\dist\win_pyinstaller") { Remove-Item -Recurse -Force "$RootDir\dist\win_pyinstaller" }
New-Item -ItemType Directory -Path $StageDir | Out-Null

if (-not (Test-Path "$VenvDir\Scripts\python.exe")) {
  python -m venv $VenvDir
}
& "$VenvDir\Scripts\python.exe" -m pip install --upgrade pip
& "$VenvDir\Scripts\pip.exe" install -r "$RootDir\requirements.txt" pyinstaller

$IconPath = "$RootDir\assets\apex_icon.ico"
$PyInstallerArgs = @(
  "--noconfirm",
  "--onedir",
  "--windowed",
  "--name", "APEX",
  "--add-data", "$RootDir\assets;assets",
  "--add-data", "$RootDir\VERSION;.",
  "--hidden-import", "platform_adapters",
  "--hidden-import", "platform_adapters.windows_adapter",
  "--hidden-import", "keyring.backends.Windows",
  "--hidden-import", "pydantic_settings",
  "--hidden-import", "sounddevice",
  "--hidden-import", "google.genai",
  "--hidden-import", "websockets",
  "--hidden-import", "cryptography",
  "--hidden-import", "qrcode",
  "--hidden-import", "PIL",
  "--collect-submodules", "platform_adapters",
  "--collect-data", "tzdata",
  "--exclude-module", "PySide6.QtWebEngineCore",
  "--exclude-module", "PySide6.QtWebEngineWidgets",
  "--distpath", "$RootDir\dist\win_pyinstaller",
  "--workpath", "$RootDir\build\win_pyinstaller"
)
if (Test-Path $IconPath) {
  $PyInstallerArgs += @("--icon", $IconPath)
}
$PyInstallerArgs += "$RootDir\main.py"

& "$VenvDir\Scripts\pyinstaller.exe" @PyInstallerArgs
if ($LASTEXITCODE -ne 0) {
  throw "PyInstaller failed with exit code $LASTEXITCODE"
}

Copy-Item -Recurse -Force "$RootDir\dist\win_pyinstaller\APEX\*" $StageDir

$IsccCandidates = @(
  "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
  "${env:ProgramFiles}\Inno Setup 6\ISCC.exe",
  "C:\ProgramData\chocolatey\bin\ISCC.exe"
)
$Iscc = $IsccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $Iscc) {
  $cmd = Get-Command iscc -ErrorAction SilentlyContinue
  if ($cmd) { $Iscc = $cmd.Source }
}

if ($Iscc) {
  & $Iscc "/DMyAppVersion=$Version" "$PSScriptRoot\apex.iss"
  if ($LASTEXITCODE -ne 0) {
    throw "ISCC failed with exit code $LASTEXITCODE"
  }
  Write-Host "Created Windows installer under $RootDir\dist\"
} else {
  throw "Inno Setup 6 (ISCC.exe) not found. Cannot build Windows installer."
}
