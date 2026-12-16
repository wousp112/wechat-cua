#!/usr/bin/env python3
"""Find the smallest move that leaves a strip of the WeChat main window uncovered.

WeChat for Mac (Qt) stops painting while its window is fully covered by other
windows, so a background screenshot shows an old frame. If a few points of the
window are visible, WeChat keeps painting and the screenshot is current.

Two modes:
  wx_uncover.py                 print geometry only; moves nothing
  wx_uncover.py --shot OUT.png  take a fresh screenshot of the main window:
                                move it to `peek` if covered, capture, and
                                always move it back to `original`

Moves and captures go through the Cua Driver daemon (`cua-driver call`), which
already has Accessibility and Screen Recording. Exit code 3 means no fresh
frame is possible this way (not_on_screen / no_free_strip): bring WeChat to
the front briefly instead.

Needs: macOS, the `cua-driver` CLI on PATH, stock python3. No extra modules.

Output (JSON):
  covered   true if no part of the window is visible now
  original  current frame {x, y, width, height}
  peek      frame to set for an uncovered strip (null if not needed or not found)
  reason    why peek is null when covered (not_on_screen / no_free_strip)
"""
import json
import subprocess
import sys
import time

STRIP = 8      # points of window that must be uncovered
STEP = 4       # grid step when searching for a free spot


def cua(tool, args):
    out = subprocess.run(["cua-driver", "call", tool, json.dumps(args)],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def screens():
    """Screen rects in top-left coordinates: (x, y_top_allowed, right, bottom)."""
    js = ('ObjC.import("AppKit");var s=$.NSScreen.screens,o=[];'
          'for(var i=0;i<s.count;i++){var f=s.objectAtIndex(i).frame,'
          'v=s.objectAtIndex(i).visibleFrame;o.push([f.origin.x,f.origin.y,'
          'f.size.width,f.size.height,v.origin.y+v.size.height].join(","))}o.join(";")')
    raw = subprocess.run(["osascript", "-l", "JavaScript", "-e", js],
                         capture_output=True, text=True, check=True).stdout.strip()
    rows = [list(map(float, r.split(","))) for r in raw.split(";") if r]
    main_h = rows[0][3]
    out = []
    for x, y, w, h, vis_top in rows:
        top = main_h - (y + h)
        menu_top = main_h - vis_top          # below the menu bar
        out.append((x, max(top, menu_top), x + w, top + h))
    return out


def covered_at(px, py, rects):
    return any(x <= px < x + w and y <= py < y + h for x, y, w, h in rects)


def free_square(px, py, rects, scr):
    for dx in (0, STRIP - 1):
        for dy in (0, STRIP - 1):
            qx, qy = px + dx, py + dy
            if not any(sx <= qx < sr and sy <= qy < sb for sx, sy, sr, sb in scr):
                return False
            if covered_at(qx, qy, rects):
                return False
    return True


def main():
    shot = None
    if len(sys.argv) == 3 and sys.argv[1] == "--shot":
        shot = sys.argv[2]
    elif len(sys.argv) != 1:
        print(__doc__)
        return 2
    wins = cua("list_windows", {"app": "WeChat"})["windows"]
    mains = [w for w in wins if w.get("layer") == 0 and w["bounds"]["width"] >= 500]
    if not mains:
        print(json.dumps({"error": "wechat_main_window_not_found"}))
        return 1
    me = max(
        mains,
        key=lambda w: (
            bool(w.get("is_on_screen")),
            bool(w.get("on_current_space", True)),
            w["bounds"]["width"] * w["bounds"]["height"],
        ),
    )
    b = me["bounds"]
    orig = {k: b[k] for k in ("x", "y", "width", "height")}
    res = {"pid": me["pid"], "window_id": me["window_id"], "original": orig}
    if not me.get("is_on_screen") or not me.get("on_current_space", True):
        res.update(covered=True, peek=None, reason="not_on_screen")
        if shot:
            res["fresh"] = False
        print(json.dumps(res))
        return 3 if shot else 0

    allw = cua("list_windows", {"on_screen_only": True})["windows"]
    # z_index is only comparable within one listing: read WeChat's from this one
    z = next((w.get("z_index") for w in allw if w["window_id"] == me["window_id"]), None)
    above = [w["bounds"] for w in allw
             if w.get("layer") == 0 and w["window_id"] != me["window_id"]
             and z is not None and w.get("z_index") is not None and w["z_index"] > z]
    rects = [(r["x"], r["y"], r["width"], r["height"]) for r in above]
    scr = screens()

    best = None
    x0, y0, W, H = orig["x"], orig["y"], orig["width"], orig["height"]
    for sx, sy, sr, sb in scr:
        py = sy
        while py + STRIP <= sb:
            px = sx
            while px + STRIP <= sr:
                if free_square(px, py, rects, scr):
                    # shift the window just enough to contain this square
                    dx = 0.0
                    if px < x0:
                        dx = px - x0
                    elif px + STRIP > x0 + W:
                        dx = px + STRIP - (x0 + W)
                    dy = 0.0
                    if py < y0:
                        dy = py - y0
                    elif py + STRIP > y0 + H:
                        dy = py + STRIP - (y0 + H)
                    if y0 + dy < sy:      # title bar may not go under the menu bar
                        px += STEP
                        continue
                    cost = abs(dx) + abs(dy)
                    if best is None or cost < best[0]:
                        best = (cost, dx, dy)
                        if cost == 0:
                            break
                px += STEP
            if best and best[0] == 0:
                break
            py += STEP

    if best is None:
        res.update(covered=True, peek=None, reason="no_free_strip")
    elif best[0] == 0:
        res.update(covered=False, peek=None)
    else:
        res.update(covered=True, peek={"x": x0 + best[1], "y": y0 + best[2],
                                       "width": W, "height": H})
    if shot:
        return take_shot(res, shot)
    print(json.dumps(res, ensure_ascii=False))
    return 0


def set_frame(pid, wid, f):
    cua("set_window_frame", {"pid": pid, "window_id": wid, "x": f["x"], "y": f["y"],
                             "width": f["width"], "height": f["height"]})


def take_shot(res, out):
    if res.get("covered") and not res.get("peek"):
        res["fresh"] = False
        print(json.dumps(res, ensure_ascii=False))
        return 3
    pid, wid = res["pid"], res["window_id"]
    moved = False
    try:
        if res.get("peek"):
            set_frame(pid, wid, res["peek"])
            moved = True
            time.sleep(0.4)           # give WeChat time to paint
        cua("get_window_state", {"pid": pid, "window_id": wid,
                                 "include_accessibility_tree": False,
                                 "max_image_dimension": 0,
                                 "screenshot_out_file": out})
    finally:
        if moved:
            set_frame(pid, wid, res["original"])
    res.update(fresh=True, screenshot=out)
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
