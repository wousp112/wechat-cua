#!/usr/bin/env python3
"""Background trackpad-style scrolling for WeChat for Mac via CGEventPostToPid.

Constructs a continuous macOS trackpad scroll event sequence using
CGEventCreateScrollWheelEvent2 (pixel units, kCGScrollWheelEventIsContinuous,
CGScrollPhase, and optional CGMomentumScrollPhase) and dispatches each event
directly to the target process via CGEventPostToPid at the target window point.
WeChat stays in the background and the real hardware cursor does not move.

Usage:
  wx_scroll.py up                          # scroll chat area up 480 px
  wx_scroll.py down --pane list --pixels 280
  wx_scroll.py up --x 650 --y 400          # window-local points
  wx_scroll.py up --x 1300 --y 800 --coord-space screenshot-px
  wx_scroll.py up --mode trackpad          # force phased trackpad sequence
  wx_scroll.py down --mode pixel           # force phase=0 pixel wheel sequence
  wx_scroll.py up --dry-run                # print plan JSON without posting

Exit codes:
  0  ok
  1  WeChat main window / target pid not found
  2  invalid usage
  5  user kept typing or dictating beyond --ime-timeout
  6  missing Accessibility / PostEvent permission (CGPreflightPostEventAccess)

Needs: macOS, stock python3, Accessibility permission for the host running
this script, and ime_busy.py next to this file.
"""
import argparse
import ctypes
import ctypes.util
import json
import math
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import ime_busy  # noqa: E402

cf = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation"))
cg = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreGraphics"))

vp = ctypes.c_void_p


class CGPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


class CGSize(ctypes.Structure):
    _fields_ = [("width", ctypes.c_double), ("height", ctypes.c_double)]


class CGRect(ctypes.Structure):
    _fields_ = [("origin", CGPoint), ("size", CGSize)]


cf.CFArrayGetCount.restype = ctypes.c_long
cf.CFArrayGetCount.argtypes = [vp]
cf.CFArrayGetValueAtIndex.restype = vp
cf.CFArrayGetValueAtIndex.argtypes = [vp, ctypes.c_long]
cf.CFDictionaryGetValue.restype = vp
cf.CFDictionaryGetValue.argtypes = [vp, vp]
cf.CFStringCreateWithCString.restype = vp
cf.CFStringCreateWithCString.argtypes = [vp, ctypes.c_char_p, ctypes.c_uint32]
cf.CFStringGetCString.restype = ctypes.c_bool
cf.CFStringGetCString.argtypes = [vp, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
cf.CFNumberGetValue.restype = ctypes.c_bool
cf.CFNumberGetValue.argtypes = [vp, ctypes.c_int, vp]
cf.CFRelease.argtypes = [vp]

cg.CGWindowListCopyWindowInfo.restype = vp
cg.CGWindowListCopyWindowInfo.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
cg.CGPreflightPostEventAccess.restype = ctypes.c_bool
cg.CGEventSourceCreate.restype = vp
cg.CGEventSourceCreate.argtypes = [ctypes.c_int32]
cg.CGEventCreateScrollWheelEvent2.restype = vp
cg.CGEventCreateScrollWheelEvent2.argtypes = [
    vp,
    ctypes.c_uint32,
    ctypes.c_uint32,
    ctypes.c_int32,
    ctypes.c_int32,
    ctypes.c_int32,
]
cg.CGEventSetLocation.argtypes = [vp, CGPoint]
cg.CGEventGetLocation.restype = CGPoint
cg.CGEventGetLocation.argtypes = [vp]
cg.CGEventSetWindowLocation.argtypes = [vp, CGPoint]
cg.CGEventGetWindowLocation.restype = CGPoint
cg.CGEventGetWindowLocation.argtypes = [vp]
cg.CGEventSetIntegerValueField.argtypes = [vp, ctypes.c_uint32, ctypes.c_int64]
cg.CGEventGetIntegerValueField.restype = ctypes.c_int64
cg.CGEventGetIntegerValueField.argtypes = [vp, ctypes.c_uint32]
cg.CGEventGetDoubleValueField.restype = ctypes.c_double
cg.CGEventGetDoubleValueField.argtypes = [vp, ctypes.c_uint32]
cg.CGEventPostToPid.argtypes = [ctypes.c_int32, vp]
cg.CGGetDisplaysWithPoint.restype = ctypes.c_int32
cg.CGGetDisplaysWithPoint.argtypes = [
    CGPoint,
    ctypes.c_uint32,
    ctypes.POINTER(ctypes.c_uint32),
    ctypes.POINTER(ctypes.c_uint32),
]
cg.CGMainDisplayID.restype = ctypes.c_uint32
cg.CGDisplayBounds.restype = CGRect
cg.CGDisplayBounds.argtypes = [ctypes.c_uint32]
cg.CGDisplayCopyDisplayMode.restype = vp
cg.CGDisplayCopyDisplayMode.argtypes = [ctypes.c_uint32]
cg.CGDisplayModeGetPixelWidth.restype = ctypes.c_size_t
cg.CGDisplayModeGetPixelWidth.argtypes = [vp]
cg.CGDisplayModeRelease.argtypes = [vp]

UTF8 = 0x08000100
CF_NUMBER_SINT64 = 4
CF_NUMBER_DOUBLE = 13

# CoreGraphics scroll event constants (CGEventTypes.h)
CG_SCROLL_UNIT_PIXEL = 0
CG_EVENT_SOURCE_HID_SYSTEM = 1

FIELD_WINDOW_NUMBER = 51
FIELD_SCROLL_IS_CONTINUOUS = 88
FIELD_SCROLL_PHASE = 99
FIELD_SCROLL_MOMENTUM_PHASE = 123
FIELD_SCROLL_POINT_DELTA_1 = 96
FIELD_SCROLL_POINT_DELTA_2 = 97
FIELD_SCROLL_FIXED_DELTA_1 = 93
FIELD_SCROLL_DELTA_1 = 11

SCROLL_PHASE_BEGAN = 1
SCROLL_PHASE_CHANGED = 2
SCROLL_PHASE_ENDED = 4

MOMENTUM_NONE = 0
MOMENTUM_BEGIN = 1
MOMENTUM_CONTINUE = 2
MOMENTUM_END = 3


def _cfstr(s):
    return cf.CFStringCreateWithCString(None, s.encode("utf-8"), UTF8)


def _pystr(ref):
    if not ref:
        return None
    buf = ctypes.create_string_buffer(1024)
    return buf.value.decode("utf-8", errors="replace") if cf.CFStringGetCString(ref, buf, 1024, UTF8) else None


def _pynum(ref, kind=CF_NUMBER_SINT64):
    if not ref:
        return None
    out = ctypes.c_double() if kind == CF_NUMBER_DOUBLE else ctypes.c_int64()
    return out.value if cf.CFNumberGetValue(ref, kind, ctypes.byref(out)) else None


K_PID = _cfstr("kCGWindowOwnerPID")
K_OWNER = _cfstr("kCGWindowOwnerName")
K_NUM = _cfstr("kCGWindowNumber")
K_LAYER = _cfstr("kCGWindowLayer")
K_BOUNDS = _cfstr("kCGWindowBounds")
K_ONSCREEN = _cfstr("kCGWindowIsOnscreen")
K_X, K_Y, K_W, K_H = _cfstr("X"), _cfstr("Y"), _cfstr("Width"), _cfstr("Height")


def can_post_events():
    """Return True if this process is allowed to post synthetic CGEvents."""
    return bool(cg.CGPreflightPostEventAccess())


def _wechat_pids():
    r = subprocess.run(
        ["pgrep", "-f", r"WeChat\.app/Contents/MacOS/WeChat$"],
        capture_output=True,
        text=True,
    )
    return {int(p) for p in r.stdout.split() if p.isdigit()}


def find_wechat_window(target_pid=None):
    """Return the main WeChat window dict {pid, window_id, frame} or None."""
    pids = {target_pid} if target_pid is not None else _wechat_pids()
    arr = cg.CGWindowListCopyWindowInfo(0, 0)  # kCGWindowListOptionAll
    if not arr:
        return None
    candidates = []
    try:
        count = cf.CFArrayGetCount(arr)
        for i in range(count):
            d = cf.CFArrayGetValueAtIndex(arr, i)
            pid = _pynum(cf.CFDictionaryGetValue(d, K_PID))
            owner = _pystr(cf.CFDictionaryGetValue(d, K_OWNER))
            if pids:
                if pid not in pids:
                    continue
            elif owner not in ("WeChat", "微信"):
                continue
            layer = _pynum(cf.CFDictionaryGetValue(d, K_LAYER))
            if layer != 0:
                continue
            b = cf.CFDictionaryGetValue(d, K_BOUNDS)
            if not b:
                continue
            w = _pynum(cf.CFDictionaryGetValue(b, K_W), CF_NUMBER_DOUBLE) or 0.0
            h = _pynum(cf.CFDictionaryGetValue(b, K_H), CF_NUMBER_DOUBLE) or 0.0
            if w < 500 or h < 300:
                continue
            x = _pynum(cf.CFDictionaryGetValue(b, K_X), CF_NUMBER_DOUBLE) or 0.0
            y = _pynum(cf.CFDictionaryGetValue(b, K_Y), CF_NUMBER_DOUBLE) or 0.0
            wid = _pynum(cf.CFDictionaryGetValue(d, K_NUM))
            onscreen = bool(_pynum(cf.CFDictionaryGetValue(d, K_ONSCREEN)) or 0)
            candidates.append({
                "pid": int(pid),
                "window_id": int(wid),
                "on_screen": onscreen,
                "frame": {"x": float(x), "y": float(y), "width": float(w), "height": float(h)},
            })
    finally:
        cf.CFRelease(arr)
    if not candidates:
        return None
    return max(
        candidates,
        key=lambda c: (1 if c["on_screen"] else 0, c["frame"]["width"] * c["frame"]["height"]),
    )


def display_scale_at(gx, gy):
    """Return backing scale factor (e.g. 2.0 on Retina) at global point (gx, gy)."""
    did = ctypes.c_uint32(0)
    cnt = ctypes.c_uint32(0)
    err = cg.CGGetDisplaysWithPoint(CGPoint(float(gx), float(gy)), 1, ctypes.byref(did), ctypes.byref(cnt))
    display_id = did.value if (err == 0 and cnt.value > 0) else cg.CGMainDisplayID()
    bounds = cg.CGDisplayBounds(display_id)
    if bounds.size.width <= 0:
        return 1.0
    mode = cg.CGDisplayCopyDisplayMode(display_id)
    if not mode:
        return 1.0
    try:
        pw = cg.CGDisplayModeGetPixelWidth(mode)
    finally:
        cg.CGDisplayModeRelease(mode)
    return float(pw) / float(bounds.size.width) if pw > 0 else 1.0


def resolve_target_point(frame, pane="chat", x=None, y=None, coord_space="local-pt", scale=None):
    """Compute global display point (gx, gy) inside or matching the given frame."""
    fx, fy, fw, fh = frame["x"], frame["y"], frame["width"], frame["height"]
    if x is not None and y is not None:
        if coord_space == "global-pt":
            return float(x), float(y)
        if coord_space == "screenshot-px":
            s = float(scale) if scale is not None else display_scale_at(fx + fw / 2.0, fy + fh / 2.0)
            return fx + float(x) / s, fy + float(y) / s
        return fx + float(x), fy + float(y)

    if pane == "list":
        lx = min(max(210.0, 70.0), max(70.0, fw - 20.0))
        ly = min(max(fh * 0.50, 100.0), max(100.0, fh - 40.0))
    elif pane == "center":
        lx = fw * 0.50
        ly = fh * 0.50
    else:  # "chat": right-hand message area (starts past ~40% sidebar+list, above input box)
        lx = min(max(fw * 0.70, 400.0 if fw > 500 else fw * 0.65), max(20.0, fw - 40.0))
        ly = min(max(fh * 0.45, 100.0), max(100.0, fh - 160.0 if fh > 260 else fh * 0.50))
    return fx + lx, fy + ly


def _distribute_deltas(total, weights):
    """Split signed integer `total` across `weights` preserving exact integer sum."""
    if total == 0 or not weights:
        return []
    sign = 1 if total > 0 else -1
    mag = abs(int(total))
    wsum = sum(weights)
    if wsum <= 0:
        weights = [1.0] * len(weights)
        wsum = float(len(weights))
    out = []
    prev = 0
    acc = 0.0
    for w in weights:
        acc += (w / wsum) * mag
        cur = int(round(acc))
        d = cur - prev
        if d > 0:
            out.append(sign * d)
        prev = cur
    diff = mag - prev
    if diff != 0:
        if out:
            out[-1] += sign * diff
        else:
            out.append(sign * diff)
    return out


def build_scroll_sequence(direction, pixels=480, steps=None, momentum=True):
    """Build a list of (scroll_phase, momentum_phase, dy, dx) trackpad events.

    CoreGraphics scrollWheelEvent2 pixel convention:
      dy > 0 scrolls UP (older messages), dy < 0 scrolls DOWN (newer messages)
      dx > 0 scrolls LEFT, dx < 0 scrolls RIGHT
    """
    if direction not in ("up", "down", "left", "right"):
        raise ValueError(f"unsupported direction: {direction}")
    pixels = int(pixels)
    if pixels <= 0:
        raise ValueError("pixels must be > 0")

    vertical = direction in ("up", "down")
    sign = 1 if direction in ("up", "left") else -1
    signed_total = sign * pixels

    use_mom = bool(momentum and pixels >= 40 and (steps is None or steps >= 8))
    if use_mom:
        active_mag = round(pixels * 0.75)
        mom_mag = pixels - active_mag
        if mom_mag < 4:
            active_mag, mom_mag = pixels, 0
            use_mom = False
    else:
        active_mag, mom_mag = pixels, 0

    target_move = steps if steps is not None else (38 if use_mom else 24)
    target_move = max(1, int(target_move))

    if use_mom:
        n_active = max(2, min(active_mag, round(target_move * 0.66)))
        n_mom = max(2, min(mom_mag, target_move - n_active))
    else:
        n_active = max(1, min(active_mag, target_move))
        n_mom = 0

    active_weights = [
        0.35 + 0.65 * math.sin(math.pi * (i + 0.5) / n_active)
        for i in range(n_active)
    ]
    active_deltas = _distribute_deltas(sign * active_mag, active_weights)

    events = []
    for idx, val in enumerate(active_deltas):
        phase = SCROLL_PHASE_BEGAN if idx == 0 else SCROLL_PHASE_CHANGED
        dy, dx = (val, 0) if vertical else (0, val)
        events.append((phase, MOMENTUM_NONE, dy, dx))
    events.append((SCROLL_PHASE_ENDED, MOMENTUM_NONE, 0, 0))

    if use_mom and n_mom > 0:
        mom_weights = [
            math.exp(-2.2 * i / max(1, n_mom - 1))
            for i in range(n_mom)
        ]
        mom_deltas = _distribute_deltas(sign * mom_mag, mom_weights)
        if mom_deltas:
            for idx, val in enumerate(mom_deltas):
                mphase = MOMENTUM_BEGIN if idx == 0 else MOMENTUM_CONTINUE
                dy, dx = (val, 0) if vertical else (0, val)
                events.append((0, mphase, dy, dx))
            events.append((0, MOMENTUM_END, 0, 0))

    assert sum(e[2] for e in events) == (signed_total if vertical else 0)
    assert sum(e[3] for e in events) == (0 if vertical else signed_total)
    return events


def build_pixel_sequence(direction, pixels=480, steps=None, chunk=48):
    """Build a phase=0 continuous pixel wheel sequence for WeChat's left list."""
    if direction not in ("up", "down", "left", "right"):
        raise ValueError(f"unsupported direction: {direction}")
    pixels = int(pixels)
    if pixels <= 0:
        raise ValueError("pixels must be > 0")
    vertical = direction in ("up", "down")
    sign = 1 if direction in ("up", "left") else -1
    signed_total = sign * pixels
    n = max(1, min(pixels, int(steps) if steps is not None else max(1, math.ceil(pixels / float(chunk)))))
    deltas = _distribute_deltas(signed_total, [1.0] * n)
    events = [
        (0, 0, val if vertical else 0, 0 if vertical else val)
        for val in deltas
    ]
    assert sum(e[2] for e in events) == (signed_total if vertical else 0)
    assert sum(e[3] for e in events) == (0 if vertical else signed_total)
    return events


def choose_scroll_mode(requested_mode, pane, lx, frame_width):
    """Resolve auto mode: phased trackpad for chat/center, phase=0 pixel for left list."""
    if requested_mode in ("trackpad", "pixel"):
        return requested_mode
    if pane == "list":
        return "pixel"
    if lx is not None and frame_width > 0 and lx < frame_width * 0.42:
        return "pixel"
    return "trackpad"


def create_scroll_cg_event(
    source, gx, gy, scroll_phase, momentum_phase, dy, dx, window_id=None, lx=None, ly=None
):
    """Create a configured CoreGraphics trackpad scroll event (caller must CFRelease)."""
    ev = cg.CGEventCreateScrollWheelEvent2(
        source, CG_SCROLL_UNIT_PIXEL, 2, int(dy), int(dx), 0
    )
    if not ev:
        raise RuntimeError("CGEventCreateScrollWheelEvent2 returned NULL")
    cg.CGEventSetLocation(ev, CGPoint(float(gx), float(gy)))
    if window_id is not None:
        cg.CGEventSetIntegerValueField(ev, FIELD_WINDOW_NUMBER, int(window_id))
    # Must run after CGEventSetLocation, which resets WindowLocation to (-1, -1).
    if lx is not None and ly is not None:
        cg.CGEventSetWindowLocation(ev, CGPoint(float(lx), float(ly)))
    cg.CGEventSetIntegerValueField(ev, FIELD_SCROLL_IS_CONTINUOUS, 1)
    cg.CGEventSetIntegerValueField(ev, FIELD_SCROLL_PHASE, int(scroll_phase))
    cg.CGEventSetIntegerValueField(ev, FIELD_SCROLL_MOMENTUM_PHASE, int(momentum_phase))
    return ev


def dispatch_scroll(pid, gx, gy, events, duration=0.55, window_id=None, lx=None, ly=None):
    """Post a sequence of trackpad scroll events to `pid` via CGEventPostToPid."""
    src = cg.CGEventSourceCreate(CG_EVENT_SOURCE_HID_SYSTEM)
    interval = max(0.0, float(duration)) / max(1, len(events) - 1) if len(events) > 1 else 0.0
    t0 = time.monotonic()
    try:
        for idx, (sphase, mphase, dy, dx) in enumerate(events):
            ev = create_scroll_cg_event(
                src, gx, gy, sphase, mphase, dy, dx,
                window_id=window_id, lx=lx, ly=ly,
            )
            try:
                cg.CGEventPostToPid(int(pid), ev)
            finally:
                cf.CFRelease(ev)
            if interval > 0 and idx + 1 < len(events):
                next_t = t0 + (idx + 1) * interval
                rem = next_t - time.monotonic()
                if rem > 0:
                    time.sleep(rem)
    finally:
        if src:
            cf.CFRelease(src)
    return round(time.monotonic() - t0, 4)


def wait_ime(timeout=120.0):
    """Wait until user is not typing or dictating (Hard Rule 8)."""
    deadline = time.time() + float(timeout)
    while True:
        st = ime_busy.status("DoubaoIme", 3.0, 8.0)
        if not st["busy"]:
            time.sleep(0.5)
            st = ime_busy.status("DoubaoIme", 3.0, 8.0)
            if not st["busy"]:
                return st
        if time.time() > deadline:
            raise TimeoutError(st["reasons"])
        time.sleep(0.25)


def scroll_window(
    direction,
    pixels=480,
    *,
    pane="chat",
    x=None,
    y=None,
    coord_space="local-pt",
    scale=None,
    pid=None,
    window_id=None,
    window_frame=None,
    mode="auto",
    steps=None,
    duration=0.55,
    momentum=True,
    wait_for_ime=True,
    ime_timeout=120.0,
    dry_run=False,
):
    """High-level entry point for background WeChat trackpad scrolling."""
    if window_frame is None or pid is None:
        if coord_space == "global-pt" and pid is not None and x is not None and y is not None:
            win = {"pid": int(pid), "window_id": window_id, "frame": {"x": 0.0, "y": 0.0, "width": 0.0, "height": 0.0}}
        else:
            win = find_wechat_window(target_pid=pid)
            if not win:
                return {"ok": False, "error": "wechat_main_window_not_found"}, 1
    else:
        win = {"pid": int(pid), "window_id": window_id, "frame": window_frame}

    gx, gy = resolve_target_point(
        win["frame"], pane=pane, x=x, y=y, coord_space=coord_space, scale=scale
    )
    lx = (gx - win["frame"]["x"]) if win["frame"]["width"] > 0 else None
    ly = (gy - win["frame"]["y"]) if win["frame"]["height"] > 0 else None
    resolved_mode = choose_scroll_mode(mode, pane, lx, win["frame"]["width"])
    if resolved_mode == "pixel":
        events = build_pixel_sequence(direction, pixels=pixels, steps=steps)
        eff_duration = min(float(duration), max(0.05, len(events) * 0.02)) if duration > 0 else 0.0
    else:
        events = build_scroll_sequence(direction, pixels=pixels, steps=steps, momentum=momentum)
        eff_duration = float(duration)

    result = {
        "ok": True,
        "pid": win["pid"],
        "window_id": win["window_id"],
        "window_frame": win["frame"],
        "target": {"x": round(gx, 2), "y": round(gy, 2)},
        "direction": direction,
        "mode": resolved_mode,
        "pixels": int(pixels),
        "events": len(events),
        "momentum": bool(resolved_mode == "trackpad" and momentum and any(e[1] != 0 for e in events)),
        "dry_run": bool(dry_run),
    }

    if dry_run:
        result["duration_s"] = round(eff_duration, 4)
        result["total_dy"] = sum(e[2] for e in events)
        result["total_dx"] = sum(e[3] for e in events)
        result["events_preview"] = [
            {"scroll_phase": e[0], "momentum_phase": e[1], "dy": e[2], "dx": e[3]}
            for e in events
        ]
        return result, 0

    if not can_post_events():
        return {
            "ok": False,
            "error": "post_event_access_denied",
            "note": "Grant Accessibility permission to the host running wx_scroll.py.",
        }, 6

    if wait_for_ime:
        try:
            wait_ime(timeout=ime_timeout)
        except TimeoutError as exc:
            return {
                "ok": False,
                "error": "user_typing",
                "reasons": list(exc.args[0]),
                "note": "the user kept typing or dictating; nothing was posted",
            }, 5

    elapsed = dispatch_scroll(
        win["pid"], gx, gy, events, duration=eff_duration,
        window_id=win["window_id"], lx=lx, ly=ly,
    )
    result["duration_s"] = elapsed
    return result, 0


def parse_args(argv):
    ap = argparse.ArgumentParser(
        description="Background trackpad-style scroll for WeChat via CGEventPostToPid."
    )
    ap.add_argument(
        "pos_direction",
        nargs="?",
        choices=["up", "down", "left", "right"],
        help="Scroll direction (up/down/left/right)",
    )
    ap.add_argument(
        "-d", "--direction",
        dest="opt_direction",
        choices=["up", "down", "left", "right"],
        help="Scroll direction (alternative flag form)",
    )
    ap.add_argument("--pixels", type=int, default=480, help="Total scroll distance in points/pixels (default 480)")
    ap.add_argument("--steps", type=int, default=None, help="Target movement event count (default 38 with momentum, 24 without)")
    ap.add_argument("--duration", type=float, default=0.55, help="Total gesture duration in seconds (default 0.55)")
    ap.add_argument("--no-momentum", action="store_true", help="Disable trailing trackpad momentum phase")
    ap.add_argument("--mode", choices=["auto", "trackpad", "pixel"], default="auto", help="Event mode: auto (trackpad for chat/center, pixel for list), trackpad, or pixel")
    ap.add_argument("--pane", choices=["chat", "list", "center"], default="chat", help="Preset window region when --x/--y omitted (default chat)")
    ap.add_argument("--x", type=float, default=None, help="Target X coordinate")
    ap.add_argument("--y", type=float, default=None, help="Target Y coordinate")
    ap.add_argument(
        "--coord-space",
        choices=["local-pt", "global-pt", "screenshot-px"],
        default="local-pt",
        help="Coordinate system for --x/--y (default local-pt)",
    )
    ap.add_argument("--scale", type=float, default=None, help="Override backing scale factor for screenshot-px")
    ap.add_argument("--pid", type=int, default=None, help="Explicit target PID (defaults to WeChat)")
    ap.add_argument("--window-id", type=int, default=None, help="Explicit target CGWindowID (auto-detected when omitted)")
    ap.add_argument("--ime-timeout", type=float, default=120.0, help="Seconds to wait for user IME idle (default 120)")
    ap.add_argument("--no-ime-wait", action="store_true", help="Skip ime_busy wait check")
    ap.add_argument("--dry-run", action="store_true", help="Return planned event sequence JSON without posting")
    args = ap.parse_args(argv)

    direction = args.opt_direction or args.pos_direction
    if not direction:
        ap.error("direction is required (up, down, left, right)")
    if (args.x is None) != (args.y is None):
        ap.error("--x and --y must be supplied together")
    if args.pixels <= 0:
        ap.error("--pixels must be > 0")
    if args.duration < 0:
        ap.error("--duration must be >= 0")
    args.direction = direction
    return args


def main(argv=None):
    try:
        args = parse_args(argv if argv is not None else sys.argv[1:])
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2

    res, code = scroll_window(
        args.direction,
        pixels=args.pixels,
        pane=args.pane,
        x=args.x,
        y=args.y,
        coord_space=args.coord_space,
        scale=args.scale,
        pid=args.pid,
        window_id=args.window_id,
        mode=args.mode,
        steps=args.steps,
        duration=args.duration,
        momentum=not args.no_momentum,
        wait_for_ime=not args.no_ime_wait,
        ime_timeout=args.ime_timeout,
        dry_run=args.dry_run,
    )
    print(json.dumps(res, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
