# Pull the newest server backup to this machine and check it against the live server.
#
# The VPS keeps 30 daily backups, but they sit on the same disk as the database. A second copy in
# a different failure domain is what makes the backup real, so this is the weekly off-site pull.
#
#   powershell -NoProfile -File tools\pull_backup.ps1
#   powershell -NoProfile -File tools\pull_backup.ps1 -Keep 8
param(
    [string]$TargetHost = '39.106.188.50',
    [string]$RemoteUser = 'root',
    [string]$Key = 'F:\code\sshkeys\stzb_auth_ed25519',
    [string]$KnownHosts = 'F:\code\sshkeys\known_hosts',
    [string]$LocalDir = 'F:\code\stzb_server\backups',
    [int]$Keep = 6,
    [string]$LiveUrl = 'http://39.106.188.50:8790'
)

$ErrorActionPreference = 'Stop'
$sshArgs = @('-i', $Key, '-o', 'StrictHostKeyChecking=no', '-o', "UserKnownHostsFile=$KnownHosts",
             '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', '-o', 'IdentitiesOnly=yes')

New-Item -ItemType Directory -Force -Path $LocalDir | Out-Null

$remote = 'ls -1t /opt/stzb-backups/*.db | head -1'
$latest = (& ssh @sshArgs ("{0}@{1}" -f $RemoteUser, $TargetHost) $remote).Trim()
if (-not $latest) { throw 'no backup found on the server' }
Write-Host "newest remote backup: $latest"

$name = Split-Path $latest -Leaf
$local = Join-Path $LocalDir $name
if (Test-Path $local) {
    Write-Host "already have $name (re-checking it)"
} else {
    & scp @sshArgs ("{0}@{1}:{2}" -f $RemoteUser, $TargetHost, $latest) $local
    if ($LASTEXITCODE -ne 0) { throw 'scp failed' }
    Write-Host ("downloaded {0:N1} MB" -f ((Get-Item $local).Length / 1MB))
}

# Compare the pulled file with what the live server reports. A backup that cannot cover the live
# data is worse than no backup, because it looks like one.
& py -B 'F:\code\stzb_server\tools\verify_restore.py' --backup $local --live-url $LiveUrl
if ($LASTEXITCODE -ne 0) { throw 'backup does not cover the live server' }

# Keep the newest $Keep off-site copies.
$old = Get-ChildItem $LocalDir -Filter 'stzb-*.db' | Sort-Object Name -Descending | Select-Object -Skip $Keep
foreach ($file in $old) {
    Remove-Item $file.FullName -Force
    Write-Host "pruned $($file.Name)"
}

$total = (Get-ChildItem $LocalDir -Filter 'stzb-*.db' | Measure-Object Length -Sum).Sum / 1MB
Write-Host ("off-site copies: {0} ({1:N1} MB)" -f (Get-ChildItem $LocalDir -Filter 'stzb-*.db').Count, $total)
