# Run a local shell script on the VPS over ssh, safely.
#
# Why this exists: PowerShell terminates a string piped into a native command with CRLF, so the
# LAST line of the remote script always arrives with a trailing CR. That silently broke
#   * a closing "fi"        -> bash: syntax error: unexpected end of file
#   * a trailing "--dry-run" -> the flag did not match, and a full restore ran instead.
# Strip CRs, end on an inert comment, and syntax-check the script before running it.
#
#   powershell -NoProfile -File tools\ssh_run.ps1 -Script build\drill.sh
#   powershell -NoProfile -File tools\ssh_run.ps1 -Script x.sh -Check
param(
    [Parameter(Mandatory = $true)][string]$Script,
    [string]$TargetHost = '39.106.188.50',
    [string]$RemoteUser = 'root',
    [string]$Key = 'F:\code\sshkeys\stzb_auth_ed25519',
    [string]$KnownHosts = 'F:\code\sshkeys\known_hosts',
    [switch]$Check
)

$ErrorActionPreference = 'Stop'
# PowerShell 5.1 pipes strings to native commands through $OutputEncoding, which defaults to ASCII:
# every non-ASCII character in the script silently arrives as '?'. That is how a Chinese player name
# in a drill payload ended up stored as "???".
$OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$sshArgs = @('-i', $Key, '-o', 'StrictHostKeyChecking=no', '-o', "UserKnownHostsFile=$KnownHosts",
             '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', '-o', 'IdentitiesOnly=yes')

$body = (([System.IO.File]::ReadAllText($Script)) -replace "`r", '').TrimEnd()
if (-not $body) { throw "empty script: $Script" }
$body = $body + "`n# end of remote script"

$remoteCmd = if ($Check) {
    'cat > /tmp/stzb-run.sh && bash -n /tmp/stzb-run.sh && echo SYNTAX_OK'
} else {
    'cat > /tmp/stzb-run.sh && bash -n /tmp/stzb-run.sh && bash /tmp/stzb-run.sh'
}

$previousPreference = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
$body | & ssh @sshArgs ("{0}@{1}" -f $RemoteUser, $TargetHost) $remoteCmd 2>&1 | ForEach-Object { Write-Host $_ }
$remoteExit = $LASTEXITCODE
$ErrorActionPreference = $previousPreference
if ($remoteExit -ne 0) { throw "remote script failed: $Script" }
