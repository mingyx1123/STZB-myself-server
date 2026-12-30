"""Avoid nested heredocs in the deploy script: a cron file is one line, printf is enough.

The shell heredoc for the cron entry failed with "unexpected end of file" when piped through PowerShell;
using an explicit printf keeps the remote script simple and line-ending independent.
"""

import io

PATH = r"F:\code\stzb_server\tools\deploy_to_vps.ps1"

text = io.open(PATH, encoding="utf-8").read()
START = "# Daily hot backup at 04:10"
end = text.find("chmod 644 /etc/cron.d/stzb-backup", text.find(START))
if end < 0:
    raise SystemExit("cron anchor missing")
end = text.find("\n", end) + 1

REPLACEMENT = """# Daily hot backup at 04:10 (server local time): the script keeps 30 days and never cp's a WAL db.
printf '%s\\n' '10 4 * * * root /opt/stzb-server/tools/backup.sh >> /var/log/stzb-backup.log 2>&1' \\
    > /etc/cron.d/stzb-backup
chmod 644 /etc/cron.d/stzb-backup
"""
text = text[:text.find(START)] + REPLACEMENT + text[end:]
io.open(PATH, "w", encoding="utf-8", newline="\n").write(text)
print("cron entry now written with printf")
