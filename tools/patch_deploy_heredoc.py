"""Remove the shell command substitution from the deploy heredoc (PowerShell interpolates it)."""

import io

PATH = r"F:\code\stzb_server\tools\deploy_to_vps.ps1"

text = io.open(PATH, encoding="utf-8").read()
START = "# Prove the backup path works after every deploy"
END = '"\n'
start = text.find(START)
if start < 0:
    raise SystemExit("start anchor missing")
end = text.find('\n"@', start)
if end < 0:
    raise SystemExit("end anchor missing")

REPLACEMENT = """# Prove the backup path works after every deploy (the database is ~8 MB, so this is cheap).
# No command substitution here: PowerShell interpolates $( ... ) inside this here-string.
if [ -f /opt/stzb-server/tools/backup.sh ]; then
    /opt/stzb-server/tools/backup.sh || echo 'backup: failed'
fi"""

text = text[:start] + REPLACEMENT + text[end:]
io.open(PATH, "w", encoding="utf-8", newline="\n").write(text)
print("deploy tail cleaned")
