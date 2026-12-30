# Deploy stzb_server to the VPS. ASCII only: PowerShell 5.1 mis-decodes any non-ASCII file
# without a BOM, and mojibake breaks string literals.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File F:\code\stzb_server\tools\deploy_to_vps.ps1 -DryRun
#   powershell ... -File ... -InviteCode ABC123 -AdminKey secret -ServerToken tok
#
# Prerequisite: the ssh key is already installed on the server (verified), and the Aliyun
# security group must allow TCP 8790 (only you can open that).

param(
    [string]$TargetHost = '39.106.188.50',
    [string]$RemoteUser = 'root',
    [int]$Port = 8790,
    [string]$Key = 'F:\code\sshkeys\stzb_auth_ed25519',
    [string]$KnownHosts = 'F:\code\sshkeys\known_hosts',
    [string]$InviteCode = '',
    [string]$AdminKey = '',
    [string]$ServerToken = '',
    [string]$DownloadKey = '',
    [string]$InviteSeason = '',
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
$RepoRoot = 'F:\code\stzb_server'
$Stage = Join-Path $env:TEMP 'stzb-deploy'
$RemoteDir = '/opt/stzb-server'

$sshArgs = @('-i', $Key, '-o', 'StrictHostKeyChecking=no', '-o', "UserKnownHostsFile=$KnownHosts",
             '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', '-o', 'IdentitiesOnly=yes')

function Say($m) { Write-Host "  $m" }
function Step($m) { Write-Host ""; Write-Host "== $m" -ForegroundColor Cyan }

Step '1. stage'
if (Test-Path $Stage) { Remove-Item $Stage -Recurse -Force }
New-Item -ItemType Directory -Force -Path $Stage | Out-Null

Copy-Item (Join-Path $RepoRoot 'stzb_server') -Destination $Stage -Recurse
Copy-Item (Join-Path $RepoRoot 'deploy\stzb-server.service') -Destination $Stage
# Operational scripts (backup / restore) travel with the deploy so cron can call them in place.
$toolsStage = Join-Path $Stage 'tools'
New-Item -ItemType Directory -Force -Path $toolsStage | Out-Null
Get-ChildItem (Join-Path $RepoRoot 'tools') -Filter '*.sh' | Copy-Item -Destination $toolsStage
Remove-Item (Join-Path $Stage 'stzb_server\__pycache__') -Recurse -Force -ErrorAction SilentlyContinue
# The battle parser and its name tables live inside stzb_server\parser, so nothing is staged from
# the stzb_watcher checkout any more. Failing loudly beats a deploy that silently ships a server
# which cannot parse.
foreach ($required in @('stzb_server\parser\data\hero_names.csv',
                        'stzb_server\parser\data\skill_names.csv',
                        'stzb_server\parser\battle.py')) {
    if (-not (Test-Path (Join-Path $Stage $required))) { throw "parser data missing from the stage: $required" }
}

$size = (Get-ChildItem $Stage -Recurse -File | Measure-Object Length -Sum).Sum / 1MB
Say ("staged {0:N1} MB" -f $size)

$tarball = Join-Path $env:TEMP 'stzb-deploy.tar.gz'
if (Test-Path $tarball) { Remove-Item $tarball -Force }
& tar -czf $tarball -C $Stage .
Say ("tarball {0:N1} MB" -f ((Get-Item $tarball).Length / 1MB))

if ($DryRun) {
    Step 'dry run: nothing uploaded'
    Get-ChildItem $Stage -Recurse -File | Select-Object -First 30 |
        ForEach-Object { Say $_.FullName.Replace($Stage, '') }
    Say "..."
    Say ("target: {0}@{1}:{2}" -f $RemoteUser, $TargetHost, $RemoteDir)
    return
}

Step '2. upload'
& scp @sshArgs $tarball ("{0}@{1}:/tmp/stzb-deploy.tar.gz" -f $RemoteUser, $TargetHost)
if ($LASTEXITCODE -ne 0) { throw 'scp failed' }

Step '3. install on server'
$envLines = @()
if ($InviteCode) { $envLines += "STZB_INVITE_CODE=$InviteCode" }
if ($AdminKey) { $envLines += "STZB_ADMIN_KEY=$AdminKey" }
if ($ServerToken) { $envLines += "STZB_SERVER_TOKEN=$ServerToken" }
if ($DownloadKey) { $envLines += "STZB_DOWNLOAD_KEY=$DownloadKey" }
if ($InviteSeason) { $envLines += "STZB_INVITE_SEASON=$InviteSeason" }
$envText = ($envLines -join "`n")

$remote = @"
set -e
mkdir -p $RemoteDir
tar -xzf /tmp/stzb-deploy.tar.gz -C $RemoteDir
rm -f /tmp/stzb-deploy.tar.gz
mkdir -p $RemoteDir/data $RemoteDir/tools
chmod +x $RemoteDir/tools/*.sh
# Daily hot backup at 04:10 (server local time): the script keeps 30 days and never cp's a WAL db.
printf '%s\n' '10 4 * * * root /opt/stzb-server/tools/backup.sh >> /var/log/stzb-backup.log 2>&1' \
    > /etc/cron.d/stzb-backup
chmod 644 /etc/cron.d/stzb-backup
# Ubuntu 24.04 does not ship ensurepip, so a venv needs python3.12-venv. Fewer moving parts:
# use the distro's Flask with the system interpreter.
apt-get update -qq || apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3-flask
python3 -c 'import flask; print("flask", flask.__version__)'
cat > $RemoteDir/stzb.env <<'ENVEOF'
$envText
ENVEOF
chmod 600 $RemoteDir/stzb.env
cp $RemoteDir/stzb-server.service /etc/systemd/system/stzb-server.service
systemctl daemon-reload
systemctl enable stzb-server >/dev/null 2>&1 || true
systemctl restart stzb-server
sleep 3
systemctl is-active stzb-server
curl -s -m 5 http://127.0.0.1:$Port/v1/health || echo 'health: no response'
# Prove the backup path works after every deploy (the database is ~8 MB, so this is cheap).
# Kept free of shell substitution so PowerShell does not try to evaluate it.
if [ -f /opt/stzb-server/tools/backup.sh ]; then
    /opt/stzb-server/tools/backup.sh || echo 'backup: failed'
fi
"@

# PowerShell terminates a piped string with CRLF, which would glue a stray CR onto the last
# line of the remote script (that broke a closing "fi": bash reported "unexpected end of file").
# Strip CRs and end on a comment so the injected CR is inert.
$remote = (($remote -replace "`r", '').TrimEnd()) + "`n# end of remote script"

# Native stderr must not abort the script (ssh prints warnings); the exit code decides.
$previousPreference = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
# Land the script on the server, syntax-check it, then run it: a parse error is reported
# before anything touches the live service.
$remoteCmd = 'cat > /tmp/stzb-install.sh && bash -n /tmp/stzb-install.sh && bash /tmp/stzb-install.sh'
$remote | & ssh @sshArgs ("{0}@{1}" -f $RemoteUser, $TargetHost) $remoteCmd 2>&1 | ForEach-Object { Write-Host $_ }
$remoteExit = $LASTEXITCODE
$ErrorActionPreference = $previousPreference
if ($remoteExit -ne 0) { throw 'remote install failed (see output above)' }

Write-Host ""
Write-Host "deployed." -ForegroundColor Green
Write-Host "now open TCP $Port in the Aliyun security group (only you can do this), then verify:"
Write-Host ("  py {0}\tools\verify_gate.py --base-url http://{1}:{2} --code CODE --admin-key KEY" -f $RepoRoot, $TargetHost, $Port)
