"""Drive the MuMu emulator over ADB so the game loads more battle reports.

Why this exists: 战报 arrives only when the client asks for a page of the list, so "打开战报页，一页页
往下滚" is the whole capture mechanism for report history. This script does the scrolling; the app
inside the emulator does the capturing and uploading, so nothing here parses packets.

Ported from the earlier tool (`F:\\code\\stzb\\scripts\\auto_scroll.py`), which sniffed on the PC with
scapy. That part is gone - the app captures now - but the ADB details are the same: MuMu's adb lives
in its own `shell` directory, the device is `127.0.0.1:<port>`, and the swipe has to be jittered or
the game treats identical gestures as one.

    py tools\\emulator_scroll.py --dry-run
    py tools\\emulator_scroll.py --pages 40 --delay 2.5
    py tools\\emulator_scroll.py --connect 127.0.0.1:16384 --swipe 1280,1000,1280,400

Before running: in the emulator, start capture in our app and open the 战报 page (个人 or 同盟).
After the loop the script prints how many battles the server gained, which is the only proof that
the scrolling actually produced new reports.
"""

import argparse
import json
import os
import random
import shutil
import subprocess
import sys
import time
import urllib.request

from runtime_config import BASE_URL

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

DEFAULT_ADB = r"F:\MuMu Player 12\shell\adb.exe"
DEFAULT_DEVICE = "127.0.0.1:16384"
DEFAULT_SERVER = BASE_URL


def find_adb(given):
    if given:
        return given
    if os.path.isfile(DEFAULT_ADB):
        return DEFAULT_ADB
    for name in ("adb", "adb.exe"):
        found = shutil.which(name)
        if found:
            return found
    return DEFAULT_ADB


def run(adb, device, args, timeout=15):
    command = [adb]
    if device:
        command += ["-s", device]
    command += args
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        return 1, "", str(error)
    return result.returncode, (result.stdout or ""), (result.stderr or "")


def screen_size(adb, device):
    code, out, _err = run(adb, device, ["shell", "wm", "size"])
    for token in out.replace("Override size:", "").split():
        if "x" in token:
            width, _, height = token.partition("x")
            if width.isdigit() and height.isdigit():
                return int(width), int(height)
    return 2560, 1440


def battle_count(server):
    try:
        with urllib.request.urlopen(server.rstrip("/") + "/v1/health", timeout=20) as response:
            return json.loads(response.read().decode()).get("battles")
    except Exception:
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--adb", default="", help="adb 可执行文件（默认找 MuMu 自带的）")
    parser.add_argument("--connect", default=DEFAULT_DEVICE, help="adb 设备，MuMu 默认 127.0.0.1:16384")
    parser.add_argument("--pages", type=int, default=30, help="滑动次数")
    parser.add_argument("--delay", type=float, default=2.5, help="每次滑动后的等待秒数")
    parser.add_argument("--swipe", default="", help="x1,y1,x2,y2，默认按屏幕比例算")
    parser.add_argument("--duration", type=int, default=400, help="滑动时长毫秒")
    parser.add_argument("--jitter", type=int, default=25, help="坐标随机抖动像素")
    parser.add_argument("--server", default=DEFAULT_SERVER, help="用来对比战报数量的服务器")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    adb = find_adb(args.adb)
    print("adb     :", adb, "(存在)" if os.path.isfile(adb) else "(找不到)")
    if not os.path.isfile(adb):
        raise SystemExit("找不到 adb；用 --adb 指定，例如 MuMu 目录下的 shell\\adb.exe")

    if not args.dry_run:
        code, out, err = run(adb, None, ["connect", args.connect])
        print("connect :", (out or err).strip() or code)
        code, out, _err = run(adb, args.connect, ["shell", "echo", "ok"])
        if "ok" not in out:
            raise SystemExit("ADB 连不上 %s；先在 MuMu 里开启 ADB 调试（设置 → 其他 → ADB）" % args.connect)

    width, height = screen_size(adb, args.connect)
    if args.swipe:
        x1, y1, x2, y2 = (int(value) for value in args.swipe.split(","))
    else:
        # 右侧列表区域，从下往上滑；比例来自旧脚本在 2560x1440 上的实测坐标。
        x1 = x2 = int(width * 0.62)
        y1 = int(height * 0.72)
        y2 = int(height * 0.28)
    print("screen  : %dx%d" % (width, height))
    print("swipe   : %d,%d -> %d,%d, %d ms, 抖动 ±%d" % (x1, y1, x2, y2, args.duration, args.jitter))
    print("plan    : %d 次, 间隔 %.1fs ≈ %.0f 秒" % (args.pages, args.delay, args.pages * args.delay))

    before = battle_count(args.server)
    print("战报前  :", before)
    if args.dry_run:
        print("dry run：不执行滑动")
        return 0

    for index in range(1, args.pages + 1):
        jitter = args.jitter
        code, _out, err = run(adb, args.connect, [
            "shell", "input", "swipe",
            str(x1 + random.randint(-jitter, jitter)), str(y1 + random.randint(-jitter, jitter)),
            str(x2 + random.randint(-jitter, jitter)), str(y2 + random.randint(-jitter, jitter)),
            str(args.duration),
        ])
        if code != 0:
            print("  第 %d 次滑动失败：%s" % (index, err.strip()[:120]))
        if index % 5 == 0 or index == args.pages:
            now = battle_count(args.server)
            gained = (now - before) if (now is not None and before is not None) else "?"
            print("  %d/%d 滑完，服务器战报 %s（+%s）" % (index, args.pages, now, gained))
        time.sleep(args.delay)

    after = battle_count(args.server)
    print("战报后  :", after, "(新增 %s)" % ((after - before) if (after is not None and before is not None) else "?"))
    print("提醒    : 战报是抓包攒着、停抓包或每 5 分钟才上传的，所以数字可能滞后一会儿。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
