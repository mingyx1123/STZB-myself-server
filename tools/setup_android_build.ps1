# Install the Android build environment under F:\code\tools. No administrator needed.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File F:\code\stzb_server\tools\setup_android_build.ps1
#
# ASCII ONLY. PowerShell 5.1 decodes any BOM-less script as the OEM codepage; a Chinese string
# then corrupts nearby quotes and the whole file fails to parse. Do not reintroduce non-ASCII.
#
# Does four things:
#   1. download + extract JDK 17 (Microsoft, then Azul as fallback; the Adoptium API is blocked)
#   2. download Android commandline-tools
#   3. sdkmanager: platform-tools, platforms;android-35, build-tools;35.0.1
#   4. write astzb/local.properties, then print the build commands
#
# No NDK on purpose: without it Gradle skips the native build, the APK still runs, only packet
# capture is unavailable. That is enough to verify the invite gate + snapshot path.

param(
    [string]$Root = 'F:\code\tools',
    [string]$AstzbDir = 'F:\code\stzb_watcher\astzb'
)

# 'Continue' rather than 'Stop': java, sdkmanager and py all write progress/warnings to stderr,
# and PS 5.1 turns stderr into a terminating error under 'Stop'.
$ErrorActionPreference = 'Continue'
New-Item -ItemType Directory -Force -Path $Root | Out-Null

function Say($m) { Write-Host "  $m" }
function Fail($m) { Write-Host "  !! $m" -ForegroundColor Red; exit 1 }

function Download([string]$Url, [string]$Out) {
    Say "download $Url"
    & py -B -c "import sys,urllib.request
url, out = sys.argv[1], sys.argv[2]
req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
with urllib.request.urlopen(req, timeout=120) as r, open(out, 'wb') as f:
    while True:
        chunk = r.read(1 << 20)
        if not chunk: break
        f.write(chunk)
print('  saved:', out)" $Url $Out
    if (-not (Test-Path $Out)) { return $false }
    if ((Get-Item $Out).Length -lt 1000000) { return $false }
    return $true
}

# ---------------------------------------------------------------- 1. JDK 17
$jdkDir = Join-Path $Root 'jdk17'
if (Test-Path (Join-Path $jdkDir 'bin\javac.exe')) {
    Say "JDK already present, skipping: $jdkDir"
} else {
    $jdkZip = Join-Path $Root 'jdk17.zip'
    $sources = @(
        'https://aka.ms/download-jdk/microsoft-jdk-17-windows-x64.zip',
        'https://cdn.azul.com/zulu/bin/zulu17.54.21-ca-jdk17.0.13-win_x64.zip'
    )
    $ok = $false
    foreach ($url in $sources) {
        if (Download $url $jdkZip) { $ok = $true; break }
        Say "source failed, trying next"
    }
    if (-not $ok) { Fail "all JDK sources failed; install Android Studio instead (it bundles a JDK)" }
    Say "extracting JDK..."
    Expand-Archive -LiteralPath $jdkZip -DestinationPath $Root -Force
    $extracted = Get-ChildItem $Root -Directory |
        Where-Object { $_.Name -match 'jdk-?17' -and $_.FullName -ne $jdkDir } |
        Select-Object -First 1
    if (-not $extracted) { Fail "extracted JDK folder not found; rename it to $jdkDir manually" }
    Move-Item $extracted.FullName $jdkDir -Force
    Remove-Item $jdkZip -Force -ErrorAction SilentlyContinue
    if (-not (Test-Path (Join-Path $jdkDir 'bin\javac.exe'))) { Fail "JDK incomplete (javac missing)" }
}

$env:JAVA_HOME = $jdkDir
$env:PATH = "$jdkDir\bin;$env:PATH"
Say "JAVA_HOME = $jdkDir"
$prevEap = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
$javaLine = (& java -version 2>&1 | Where-Object { "$_" -match 'version' } | Select-Object -First 1)
$ErrorActionPreference = $prevEap
Say ("java: {0}" -f $javaLine)

# ---------------------------------------------------------------- 2. commandline-tools
$sdkRoot = Join-Path $Root 'Android\Sdk'
$sdkManager = Join-Path $sdkRoot 'cmdline-tools\latest\bin\sdkmanager.bat'
if (Test-Path $sdkManager) {
    Say "commandline-tools already present, skipping"
} else {
    $toolsZip = Join-Path $Root 'cmdline-tools.zip'
    $toolsUrl = 'https://dl.google.com/android/repository/commandlinetools-win-11076708_latest.zip'
    if (-not (Download $toolsUrl $toolsZip)) { Fail "commandline-tools download failed" }
    Say "extracting commandline-tools..."
    $tmp = Join-Path $Root '_cmdtools'
    if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
    Expand-Archive -LiteralPath $toolsZip -DestinationPath $tmp -Force
    New-Item -ItemType Directory -Force -Path (Join-Path $sdkRoot 'cmdline-tools') | Out-Null
    if (Test-Path (Join-Path $sdkRoot 'cmdline-tools\latest')) {
        Remove-Item (Join-Path $sdkRoot 'cmdline-tools\latest') -Recurse -Force
    }
    Move-Item (Join-Path $tmp 'cmdline-tools') (Join-Path $sdkRoot 'cmdline-tools\latest') -Force
    Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item $toolsZip -Force -ErrorAction SilentlyContinue
    if (-not (Test-Path $sdkManager)) { Fail "sdkmanager.bat not found after extraction" }
}

$env:ANDROID_HOME = $sdkRoot
$env:ANDROID_SDK_ROOT = $sdkRoot

# ---------------------------------------------------------------- 3. SDK packages
Say "accepting licenses..."
$answers = ("y`n" * 12)
$answers | & $sdkManager --sdk_root=$sdkRoot --licenses 2>&1 | Select-Object -Last 3 |
    ForEach-Object { Say $_ }

Say "installing platform-tools / android-35 / build-tools 35.0.1 (this is the slow part)..."
& $sdkManager --sdk_root=$sdkRoot "platform-tools" "platforms;android-35" "build-tools;35.0.1" 2>&1 |
    Select-Object -Last 6 | ForEach-Object { Say $_ }

$buildTools = Join-Path $sdkRoot 'build-tools\35.0.1'
if (-not (Test-Path $buildTools)) { Fail "build-tools 35.0.1 not installed; read the output above" }
Say "build-tools ready: $buildTools"

# ---------------------------------------------------------------- 4. local.properties
$localProps = Join-Path $AstzbDir 'local.properties'
$escaped = $sdkRoot.Replace('\', '\\')
Set-Content -LiteralPath $localProps -Value "sdk.dir=$escaped" -Encoding ASCII
Say "wrote $localProps"

Write-Host ""
Write-Host "Environment ready. Next, in a new PowerShell window:"
Write-Host "  `$env:JAVA_HOME = '$jdkDir'"
Write-Host "  `$env:PATH = `"$jdkDir\bin;`$env:PATH`""
Write-Host "  `$env:ANDROID_HOME = '$sdkRoot'"
Write-Host "  cd $AstzbDir"
Write-Host "  .\gradlew.bat assembleDebug"
Write-Host ""
Write-Host "APK: $AstzbDir\app\build\outputs\apk\debug\app-debug.apk"
Write-Host ""
Write-Host "Before installing, uninstall the author's build (different signature):"
Write-Host "  adb uninstall com.local.stzb.random"
Write-Host "  adb install -r app-debug.apk"
