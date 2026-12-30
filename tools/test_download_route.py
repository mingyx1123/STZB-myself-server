"""Local check of the APK download route before deploying it.

Covers the three cases that matter: wrong key, disabled key, and a real file (including a Range
request, because Android's downloader resumes).
"""

import os
import shutil
import sys

TMP = r"F:\code\stzb_server\data\_test_dl"
os.environ["STZB_SERVER_DATA"] = TMP
os.environ["STZB_SERVER_DB"] = os.path.join(TMP, "test.db")
os.environ["STZB_SERVER_TOKEN"] = "test-token"
os.environ["STZB_ADMIN_KEY"] = "test-admin"
os.environ["STZB_INVITE_CODE"] = "TEST-CODE"
os.environ["STZB_DOWNLOAD_KEY"] = "KEY123"
os.environ["STZB_APK_DIR"] = os.path.join(TMP, "apk")
sys.path.insert(0, r"F:\code\stzb_server")

shutil.rmtree(TMP, ignore_errors=True)
os.makedirs(os.path.join(TMP, "apk"), exist_ok=True)
with open(os.path.join(TMP, "apk", "app-debug.apk"), "wb") as handle:
    handle.write(b"PK\x03\x04" + b"x" * 4096)

from stzb_server.app import create_app  # noqa: E402

failures = []


def check(name, ok, detail=""):
    print(("  PASS " if ok else "  FAIL ") + name + ((" :: " + detail) if detail and not ok else ""))
    if not ok:
        failures.append(name)


def main():
    client = create_app().test_client()

    print("1) 错误密钥应 403")
    response = client.get("/dl/WRONG/app-debug.apk")
    check("403 on wrong key", response.status_code == 403, str(response.status_code))

    print("2) 正确密钥应 200 且是附件")
    response = client.get("/dl/KEY123/app-debug.apk")
    check("200 on right key", response.status_code == 200, str(response.status_code))
    check("attachment header", "attachment" in (response.headers.get("Content-Disposition") or ""),
          response.headers.get("Content-Disposition") or "")
    check("body size", len(response.data) == 4100, str(len(response.data)))

    print("3) Range 断点续传")
    response = client.get("/dl/KEY123/app-debug.apk", headers={"Range": "bytes=0-99"})
    check("206 partial", response.status_code == 206, str(response.status_code))
    check("100 bytes", len(response.data) == 100, str(len(response.data)))

    print("4) 目录穿越与不存在文件")
    response = client.get("/dl/KEY123/../gate.py")
    check("no traversal", response.status_code in (403, 404), str(response.status_code))
    response = client.get("/dl/KEY123/nope.apk")
    check("404 missing", response.status_code == 404, str(response.status_code))

    print("5) 未配置密钥时禁用")
    import stzb_server.config as config
    original = config.DOWNLOAD_KEY
    config.DOWNLOAD_KEY = ""
    try:
        response = client.get("/dl/KEY123/app-debug.apk")
        check("404 when disabled", response.status_code == 404, str(response.status_code))
    finally:
        config.DOWNLOAD_KEY = original

    print("")
    if failures:
        print("FAILED: %s" % ", ".join(failures))
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    code = main()
    shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(code)
