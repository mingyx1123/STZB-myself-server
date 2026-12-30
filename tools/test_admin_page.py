"""Guard the admin page's JavaScript, because a broken script block fails silently.

On 2026-12-08 the page loaded fine (HTTP 200) but every button was dead: a `\\n` inside the purge
dialog had been written to `adminapi.py` as a single backslash, Python turned it into a real newline
inside a JS single-quoted string, and the whole `<script>` became a syntax error. Nothing on the
server could notice - the page still rendered - and the owner reported "点了没反应也没提示".

So: extract the script the server actually serves and have node parse it. When node is not
installed the parse check is skipped, but the structural checks below still run.

    py tools\\test_admin_page.py
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from stzb_server import adminapi  # noqa: E402

failures = []


def check(name, ok, detail=""):
    print(("  PASS " if ok else "  FAIL ") + name + ((" :: " + detail) if detail and not ok else ""))
    if not ok:
        failures.append(name)


def script_of(page):
    if "<script>" not in page or "</script>" not in page:
        return ""
    return page.split("<script>", 1)[1].split("</script>", 1)[0]


def main():
    page = adminapi.PAGE
    script = script_of(page)
    print("admin page: %d bytes, script: %d bytes" % (len(page.encode()), len(script.encode())))
    check("page has a script block", bool(script))

    # Structural checks that need nothing but Python.
    for function in ("saveKey", "loadAll", "createPass", "revokePass", "revokeDevice",
                     "purgeDevices", "loadDiagnostics"):
        check("defines %s()" % function, re.search(r"function\s+%s\s*\(" % function, script) is not None)
    check("the connect button calls saveKey()", 'onclick="saveKey()"' in page)
    check("the purge button calls purgeDevices()", 'onclick="purgeDevices()"' in page)
    # A raw newline inside a single-quoted JS string is exactly the bug above.
    broken = [line for line in script.splitlines()
              if line.count("'") % 2 == 1 and line.strip().startswith(("+", "alert", "const", "if"))]
    check("no obviously unterminated single-quoted string", not broken, str(broken[:2]))

    node = shutil.which("node")
    if node is None:
        print("  SKIP node --check (node not installed)")
    else:
        handle, path = tempfile.mkstemp(suffix=".js")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                file.write(script)
            result = subprocess.run([node, "--check", path], capture_output=True, text=True)
            check("node --check parses the script", result.returncode == 0,
                  (result.stderr or "").strip().splitlines()[:4].__str__())
        finally:
            os.remove(path)

    print()
    if failures:
        print("FAILED: %s" % ", ".join(failures))
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
