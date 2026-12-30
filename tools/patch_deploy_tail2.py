"""The comment itself must not contain shell/PowerShell substitution syntax."""

import io

PATH = r"F:\code\stzb_server\tools\deploy_to_vps.ps1"

text = io.open(PATH, encoding="utf-8").read()
START = "# Prove the backup path works after every deploy"
end = text.find('\n"@', text.find(START))
if end < 0:
    raise SystemExit("tail anchor missing")

REPLACEMENT = """# Prove the backup path works after every deploy (the database is ~8 MB, so this is cheap).
# Kept free of shell substitution so PowerShell does not try to evaluate it.
if [ -f /opt/stzb-server/tools/backup.sh ]; then
    /opt/stzb-server/tools/backup.sh || echo 'backup: failed'
fi"""

text = text[:text.find(START)] + REPLACEMENT + text[end:]
io.open(PATH, "w", encoding="utf-8", newline="\n").write(text)
print("tail rewritten without substitution syntax")
