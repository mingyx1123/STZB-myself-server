# Push lineup data to the server and import it.
#
# Two steps that belong together:
#   1. tools\fetch_lineups.py  (already run) -> data\lineups\<server>\all-teams.json
#   2. this script -> copy that file to the VPS, run the importer there, restart nothing
#
#   powershell -NoProfile -File tools\push_lineups.ps1
#   powershell -NoProfile -File tools\push_lineups.ps1 -Server X6271 -SkipImport
param(
    [string]$TargetHost = '39.106.188.50',
    [string]$RemoteUser = 'root',
    [string]$Key = 'F:\code\sshkeys\stzb_auth_ed25519',
    [string]$KnownHosts = 'F:\code\sshkeys\known_hosts',
    [string]$Server = 'X6271',
    [switch]$SkipImport
)

$ErrorActionPreference = 'Stop'
$root = 'F:\code\stzb_server'
$file = Join-Path $root "data\lineups\$Server\all-teams.json"
if (-not (Test-Path $file)) {
    throw "没有 $file；先跑 py tools\fetch_lineups.py"
}
$sshArgs = @('-i', $Key, '-o', 'StrictHostKeyChecking=no', '-o', "UserKnownHostsFile=$KnownHosts",
             '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', '-o', 'IdentitiesOnly=yes')

$remoteDir = "/opt/stzb-server/data/lineups/$Server"
Write-Host ("uploading {0:N1} MB to {1}" -f ((Get-Item $file).Length / 1MB), $remoteDir)
& ssh @sshArgs ("{0}@{1}" -f $RemoteUser, $TargetHost) "mkdir -p $remoteDir"
& scp @sshArgs $file ("{0}@{1}:{2}/all-teams.json" -f $RemoteUser, $TargetHost, $remoteDir) | Out-Null
& scp @sshArgs (Join-Path $root 'tools\import_lineups.py') ("{0}@{1}:/tmp/import_lineups.py" -f $RemoteUser, $TargetHost) | Out-Null

if ($SkipImport) {
    Write-Host "uploaded; skipping the import step"
    return
}

$previous = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
& ssh @sshArgs ("{0}@{1}" -f $RemoteUser, $TargetHost) `
    "cd /opt/stzb-server && python3 /tmp/import_lineups.py --file $remoteDir/all-teams.json --db /opt/stzb-server/data/stzb_server.db" 2>&1 | ForEach-Object { Write-Host $_ }
$remoteExit = $LASTEXITCODE
$ErrorActionPreference = $previous
if ($remoteExit -ne 0) { throw 'import failed on the server' }

Write-Host ""
Write-Host "done. check it with:" -ForegroundColor Green
Write-Host "  curl -sS -H 'X-STZB-Admin: <key>' 'http://${TargetHost}:8790/v1/lineups?season=$Server&limit=1'"
