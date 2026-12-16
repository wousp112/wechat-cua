#!/usr/bin/env python3
"""Find a chat or contact by name in WeChat's left list, in the background.

The search box's result popup only appears when WeChat is the frontmost app,
so this script does not use it. It scrolls the left list (chats or contacts,
whichever is showing) to the top, then takes a screenshot, reads it with
macOS Vision OCR and scrolls down, until a row's name equals NAME exactly or
two screens in a row are the same.

  wx_find.py NAME           find only; print the row's position
  wx_find.py NAME --open    also click the row (background), then read the
                            chat title from a fresh screenshot
  --ime-timeout SECONDS     longest wait for the user to stop typing before
                            each scroll or click (default 120)
  --scroll-backend MODE     auto (default: trackpad if PostEvent permitted,
                            else cua), trackpad, or cua

To search contacts instead of chats, click the Contacts icon in WeChat's
sidebar first (a background click works). In the contacts list, --open shows
the contact's profile card, not a chat.

Everything goes through the Cua Driver daemon (`cua-driver call`) in its own
session `wxfind`. WeChat stays in the
background and the real pointer does not move. If WeChat is fully covered, the
window is moved to show a strip (see wx_uncover.py) and moved back at the end.

Output (JSON): found, matches [{text, x, y}], screens, and with --open: title,
title_ok. x, y are pixels of a native-resolution screenshot of the main window.
Exit codes: 0 found, 1 not found, 2 usage, 3 no fresh frame possible,
4 more than one exact match (ask the user which one; nothing was clicked),
5 the user kept typing or dictating with the input method for longer than
--ime-timeout seconds (default 120); the window is moved back, nothing more
is sent, and the output has error "user_typing" with the reasons.

Before every scroll and click it waits until the user is not typing or
dictating (ime_busy.py: no key press for 3 s, no input method window on
screen, input method not recording). A background click or key can end the
user's input method session in the front app.

Needs: macOS, the `cua-driver` CLI on PATH, stock python3, wx_ocr.sh and
wx_uncover.py next to this file.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time

import ime_busy
import wx_scroll

HERE = os.path.dirname(os.path.abspath(__file__))
SESSION = "wxfind"
# Left list in window points (WeChat 4.1.8): sidebar icons end near x=60,
# the list ends near x=363, the search box ends near y=56.
LIST_X0, LIST_X1, LIST_Y0 = 60, 363, 56
SCROLL_X = 210                      # where wheel events go, in points
TITLE_X0_FRAC, TITLE_Y1 = 0.42, 56  # chat title: right of the list, top strip
TIME_TAIL = re.compile(r"[\s•·.]*(\d{1,2}[:：]\d{2}|昨天|前天|星期.|\d{1,4}[/年-]\d{1,2}([/月-]\d{1,2})?日?)\S*$")
KEEP = re.compile(r"[^0-9A-Za-z㐀-鿿]")


IME_TIMEOUT = 120.0


class UserTyping(Exception):
    pass


def wait_ime(timeout=None):
    """Block until the user is not typing or dictating; raise UserTyping on timeout."""
    deadline = time.time() + (IME_TIMEOUT if timeout is None else timeout)
    while True:
        st = ime_busy.status("DoubaoIme", 3.0, 8.0)
        if not st["busy"]:
            time.sleep(0.5)  # a pause between two words is not the end of the input
            st = ime_busy.status("DoubaoIme", 3.0, 8.0)
            if not st["busy"]:
                return
        if time.time() > deadline:
            raise UserTyping(st["reasons"])
        time.sleep(0.25)


def cua(tool, args):
    if tool in ("scroll", "click"):
        wait_ime()
    args = dict(args, session=SESSION)
    out = subprocess.run(["cua-driver", "call", tool, json.dumps(args)],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def choose_scroll_backend(requested):
    if requested == "auto":
        return "trackpad" if wx_scroll.can_post_events() else "cua"
    return requested


def scroll_list(backend, pid, wid, frame, sx_px, sy_px, scale, direction, pixels, cua_amount, duration=0.32):
    if backend == "trackpad":
        wait_ime()
        res, code = wx_scroll.scroll_window(
            direction,
            pixels=pixels,
            x=sx_px,
            y=sy_px,
            coord_space="screenshot-px",
            scale=scale,
            pid=pid,
            window_id=wid,
            window_frame=frame,
            mode="pixel",
            duration=duration,
            momentum=False,
            wait_for_ime=False,
        )
        if code != 0:
            raise RuntimeError(json.dumps(res, ensure_ascii=False))
        return res
    return cua("scroll", {
        "pid": pid,
        "window_id": wid,
        "x": sx_px,
        "y": sy_px,
        "direction": direction,
        "amount": cua_amount,
    })


def norm(s):
    return KEEP.sub("", TIME_TAIL.sub("", s)).lower()


def shot(pid, wid, path):
    cua("get_window_state", {"pid": pid, "window_id": wid,
                             "include_accessibility_tree": False,
                             "max_image_dimension": 0, "screenshot_out_file": path})


def ocr(path, box):
    out = subprocess.run(["sh", os.path.join(HERE, "wx_ocr.sh"), path] + [str(int(v)) for v in box],
                         capture_output=True, text=True, check=True).stdout
    rows = []
    for line in out.splitlines():
        m = re.match(r"(\d+) (\d+)  (.*)", line)
        if m:
            rows.append((int(m.group(1)), int(m.group(2)), m.group(3)))
    return rows


def main():
    global IME_TIMEOUT
    args = sys.argv[1:]
    do_open = "--open" in args
    args = [a for a in args if a != "--open"]
    scroll_backend_req = "auto"
    if "--scroll-backend" in args:
        i = args.index("--scroll-backend")
        try:
            scroll_backend_req = args[i + 1]
        except IndexError:
            print(__doc__)
            return 2
        if scroll_backend_req not in ("auto", "trackpad", "cua"):
            print(__doc__)
            return 2
        del args[i:i + 2]
    if "--ime-timeout" in args:
        i = args.index("--ime-timeout")
        try:
            IME_TIMEOUT = float(args[i + 1])
        except (IndexError, ValueError):
            print(__doc__)
            return 2
        del args[i:i + 2]
    if len(args) != 1:
        print(__doc__)
        return 2
    name, target = args[0], norm(args[0])
    if not target:
        print(json.dumps({"error": "empty_name"}))
        return 2

    backend = choose_scroll_backend(scroll_backend_req)
    geo = json.loads(subprocess.run([sys.executable, os.path.join(HERE, "wx_uncover.py")],
                                    capture_output=True, text=True, check=True).stdout)
    if geo.get("error") or (geo.get("covered") and not geo.get("peek")):
        print(json.dumps(dict(geo, fresh=False), ensure_ascii=False))
        return 3
    pid, wid = geo["pid"], geo["window_id"]
    tmp = tempfile.mkdtemp(prefix="wxfind_")
    png = os.path.join(tmp, "s.png")
    res = {"name": name, "found": False, "matches": [], "screens": 0, "scroll_backend": backend}
    moved = False
    try:
        active_frame = geo["original"]
        if geo.get("peek"):
            p = geo["peek"]
            cua("set_window_frame", {"pid": pid, "window_id": wid, **p})
            active_frame = p
            moved = True
            time.sleep(0.4)
        shot(pid, wid, png)                       # also gives this session pixel context
        scale = int(subprocess.run(["sips", "-g", "pixelWidth", png], capture_output=True,
                                   text=True).stdout.split()[-1]) / geo["original"]["width"]
        sx, sy = SCROLL_X * scale, 400 * scale
        if backend == "trackpad":
            for _ in range(2):
                scroll_list(backend, pid, wid, active_frame, sx, sy, scale,
                            "up", pixels=2200, cua_amount=50, duration=0.25)
        else:
            scroll_list(backend, pid, wid, active_frame, sx, sy, scale,
                        "up", pixels=2200, cua_amount=50)
        time.sleep(0.5)
        box = (LIST_X0 * scale, LIST_Y0 * scale, LIST_X1 * scale, 10000)
        prev = None
        for _ in range(60):
            shot(pid, wid, png)
            res["screens"] += 1
            rows = ocr(png, box)
            hits = [r for r in rows if norm(r[2]) == target]
            if hits:
                res["matches"] = [{"text": t, "x": x + 40, "y": y + 16} for y, x, t in hits]
                res["found"] = True
                break
            texts = [r[2] for r in rows]
            if texts == prev:
                break
            prev = texts
            scroll_list(backend, pid, wid, active_frame, sx, sy, scale,
                        "down", pixels=280, cua_amount=5, duration=0.32)
            time.sleep(0.5)
        if res["found"] and len(res["matches"]) > 1:
            print(json.dumps(res, ensure_ascii=False))
            return 4
        if res["found"] and do_open:
            m = res["matches"][0]
            cua("click", {"pid": pid, "window_id": wid, "x": m["x"], "y": m["y"]})
            time.sleep(0.8)
            shot(pid, wid, png)
            W = geo["original"]["width"] * scale
            top = ocr(png, (W * TITLE_X0_FRAC, 0, W, TITLE_Y1 * scale))
            title = top[0][2] if top else ""
            res["title"] = title
            # group titles may carry a member count, e.g. "Name(25)"
            res["title_ok"] = norm(re.sub(r"[（(]\d+[)）]$", "", title)) == target
    except UserTyping as e:
        res.update(error="user_typing", reasons=list(e.args[0]),
                   note="the user kept typing or dictating; nothing more was sent")
        print(json.dumps(res, ensure_ascii=False))
        return 5
    finally:
        if moved:
            o = geo["original"]
            cua("set_window_frame", {"pid": pid, "window_id": wid, **o})
        try:
            os.remove(png)
            os.rmdir(tmp)
        except OSError:
            pass
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res["found"] else 1


if __name__ == "__main__":
    sys.exit(main())
