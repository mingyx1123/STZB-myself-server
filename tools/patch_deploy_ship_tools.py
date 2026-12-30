"""Ship the shell tools with the deploy tarball (backup.sh / restore.sh)."""

import io

PATH = r"F:\code\stzb_server\tools\deploy_to_vps.ps1"

text = io.open(PATH, encoding="utf-8").read()
OLD = """Copy-Item (Join-Path $RepoRoot 'stzb_server') -Destination $Stage -Recurse
Copy-Item (Join-Path $RepoRoot 'deploy\\stzb-server.service') -Destination $Stage"""
NEW = """Copy-Item (Join-Path $RepoRoot 'stzb_server') -Destination $Stage -Recurse
Copy-Item (Join-Path $RepoRoot 'deploy\\stzb-server.service') -Destination $Stage
# Operational scripts (backup / restore) travel with the deploy so cron can call them in place.
$toolsStage = Join-Path $Stage 'tools'
New-Item -ItemType Directory -Force -Path $toolsStage | Out-Null
Get-ChildItem (Join-Path $RepoRoot 'tools') -Filter '*.sh' | Copy-Item -Destination $toolsStage"""
if OLD not in text:
    raise SystemExit("stage anchor missing")
io.open(PATH, "w", encoding="utf-8", newline="\n").write(text.replace(OLD, NEW, 1))
print("deploy ships the shell tools")
