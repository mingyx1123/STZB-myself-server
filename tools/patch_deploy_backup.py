"""Install the daily backup job on the VPS and prove it works.

Adds /opt/stzb-server/tools/backup.sh (shipped by the deploy tarball), installs a daily cron entry, runs
one backup immediately, and performs a dry-run restore into /tmp to confirm the file is usable.
"""

import io

DEPLOY = r"F:\code\stzb_server\tools\deploy_to_vps.ps1"

text = io.open(DEPLOY, encoding="utf-8").read()
OLD = """$remote = @\"
set -e
mkdir -p $RemoteDir
tar -xzf /tmp/stzb-deploy.tar.gz -C $RemoteDir
rm -f /tmp/stzb-deploy.tar.gz
mkdir -p $RemoteDir/data"""
NEW = """$remote = @\"
set -e
mkdir -p $RemoteDir
tar -xzf /tmp/stzb-deploy.tar.gz -C $RemoteDir
rm -f /tmp/stzb-deploy.tar.gz
mkdir -p $RemoteDir/data $RemoteDir/tools
chmod +x $RemoteDir/tools/*.sh
# Daily hot backup at 04:10 (server local time); the script keeps 30 days and refuses to cp a WAL db.
cat > /etc/cron.d/stzb-backup <<'CRONEOF'
10 4 * * * root /opt/stzb-server/tools/backup.sh >> /var/log/stzb-backup.log 2>&1
CRONEOF
chmod 644 /etc/cron.d/stzb-backup"""
if OLD not in text:
    raise SystemExit("deploy anchor missing")
text = text.replace(OLD, NEW, 1)

OLD_TAIL = """systemctl is-active stzb-server
curl -s -m 5 http://127.0.0.1:$Port/v1/health || echo 'health: no response'"""
NEW_TAIL = """systemctl is-active stzb-server
curl -s -m 5 http://127.0.0.1:$Port/v1/health || echo 'health: no response'
# Prove the backup path works after every deploy (cheap: the database is ~8 MB).
if [ -f $RemoteDir/tools/backup.sh ]; then
    $RemoteDir/tools/backup.sh || echo 'backup: failed'
    LATEST=\\\$(ls -1t /opt/stzb-backups/stzb-*.db 2>/dev/null | head -1)
    if [ -n "\\\$LATEST" ] && [ -f $RemoteDir/tools/restore.sh ]; then
        $RemoteDir/tools/restore.sh "\\\$LATEST" --dry-run || echo 'restore dry-run: failed'
    fi
fi"""
if OLD_TAIL not in text:
    raise SystemExit("deploy tail anchor missing")
text = text.replace(OLD_TAIL, NEW_TAIL, 1)
io.open(DEPLOY, "w", encoding="utf-8", newline="\n").write(text)
print("deploy installs the backup job")
