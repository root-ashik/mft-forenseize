# Build the MFT-Pro Forensic Connector APK and bundle it for desktop install.
param(
    [string]$OutputApk = "assets\connector\mft-pro-connector.apk"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$ConnectorDir = Join-Path $Root "connector-app"
$OutputPath = Join-Path $Root $OutputApk

function Find-GradleWrapper {
    $local = Join-Path $ConnectorDir "gradlew.bat"
    if (Test-Path $local) { return $local }

    $studioGradle = Get-ChildItem -Path "$env:LOCALAPPDATA\Android" -Recurse -Filter "gradlew.bat" -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($studioGradle) { return $studioGradle.FullName }

    $cmd = Get-Command gradle -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    return $null
}

$gradle = Find-GradleWrapper
if (-not $gradle) {
    Write-Error "Gradle not found. Install Android Studio or add Gradle to PATH, then re-run."
}

$studioJbr = @(
    "${env:ProgramFiles}\Android\Android Studio\jbr",
    "${env:ProgramFiles(x86)}\Android\Android Studio\jbr",
    "${env:LOCALAPPDATA}\Programs\Android Studio\jbr"
) | Where-Object { Test-Path (Join-Path $_ "bin\java.exe") } | Select-Object -First 1
if ($studioJbr) {
    $env:JAVA_HOME = $studioJbr
}

Push-Location $ConnectorDir
try {
    if ($gradle -like "*gradlew.bat") {
        & $gradle assembleRelease
    } else {
        & $gradle -p $ConnectorDir assembleRelease
    }
    if ($LASTEXITCODE -ne 0) {
        throw "Gradle build failed with exit code $LASTEXITCODE"
    }

    $built = Get-ChildItem -Path (Join-Path $ConnectorDir "app\build\outputs\apk") -Recurse -Filter "*.apk" |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1
    if (-not $built) {
        throw "APK not found under app\build\outputs\apk"
    }

    $destDir = Split-Path $OutputPath -Parent
    if (-not (Test-Path $destDir)) {
        New-Item -ItemType Directory -Path $destDir -Force | Out-Null
    }
    Copy-Item -Path $built.FullName -Destination $OutputPath -Force
    Write-Host "Connector APK bundled to $OutputPath"
}
finally {
    Pop-Location
}
