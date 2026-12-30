# Upload the built APK to the VPS so a phone that is not on the developer LAN can install it.
# Served by the existing Flask process at /dl/<key>/<file>; no extra port is opened.
# Pure ASCII: PowerShell 5.1 reads BOM-less UTF-8 as GBK and breaks non-ASCII literals.

param(
    [string]$TargetHost = '39.106.188.50',
    [string]$RemoteUser = 'root',
    [string]$Key = 'F:\code\sshkeys\stzb_auth_ed25519',
    [string]$KnownHosts = 'F:\code\sshkeys\known_hosts',
    [string]$Apk = 'F:\code\stzb_watcher\astzb\app\build\outputs\apk\debug\app-debug.apk',
    [string]$RemoteName = 'app-debug.apk',
    [string]$Alias = ''
)

$ErrorActionPreference = 'Continue'
if (-not (Test-Path $Apk)) { Write-Output "APK missing: $Apk"; exit 1 }

$sshArgs = @('-i', $Key, '-o', 'StrictHostKeyChecking=no', '-o', "UserKnownHostsFile=$KnownHosts",
             '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', '-o', 'IdentitiesOnly=yes')
$remoteDir = '/opt/stzb-server/data/apk'

$size = (Get-Item $Apk).Length / 1MB
$hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $Apk).Hash.ToLower()
Write-Output ("uploading {0:N1} MB  sha256={1}" -f $size, $hash.Substring(0, 16))

& ssh @sshArgs ("{0}@{1}" -f $RemoteUser, $TargetHost) "mkdir -p $remoteDir"
if ($LASTEXITCODE -ne 0) { Write-Output 'mkdir failed'; exit 1 }

& scp @sshArgs $Apk ("{0}@{1}:{2}/{3}" -f $RemoteUser, $TargetHost, $remoteDir, $RemoteName)
if ($LASTEXITCODE -ne 0) { Write-Output 'scp failed'; exit 1 }

if ($Alias) {
    & ssh @sshArgs ("{0}@{1}" -f $RemoteUser, $TargetHost) "cp $remoteDir/$RemoteName $remoteDir/$Alias"
}

$listing = & ssh @sshArgs ("{0}@{1}" -f $RemoteUser, $TargetHost) "ls -l $remoteDir; sha256sum $remoteDir/$RemoteName"
Write-Output $listing
Write-Output ("expected sha256: " + $hash)
