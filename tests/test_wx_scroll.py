import json
import os
import subprocess
import sys
import unittest
from unittest import mock

SCRIPTS_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "skills", "wechat-cua", "scripts")
)
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import wx_find  # noqa: E402
import wx_scroll  # noqa: E402


class TestBuildScrollSequence(unittest.TestCase):
    def test_up_with_momentum_lifecycle_and_sum(self):
        seq = wx_scroll.build_scroll_sequence("up", pixels=480, momentum=True)
        self.assertGreaterEqual(len(seq), 20)
        self.assertEqual(sum(e[2] for e in seq), 480)
        self.assertEqual(sum(e[3] for e in seq), 0)

        # Active finger phase: Began -> Changed* -> Ended(0)
        self.assertEqual(seq[0][0], wx_scroll.SCROLL_PHASE_BEGAN)
        self.assertEqual(seq[0][1], wx_scroll.MOMENTUM_NONE)
        self.assertGreater(seq[0][2], 0)

        end_idx = next(i for i, e in enumerate(seq) if e[0] == wx_scroll.SCROLL_PHASE_ENDED)
        self.assertEqual((seq[end_idx][2], seq[end_idx][3]), (0, 0))
        for e in seq[1:end_idx]:
            self.assertEqual(e[0], wx_scroll.SCROLL_PHASE_CHANGED)
            self.assertEqual(e[1], wx_scroll.MOMENTUM_NONE)
            self.assertGreater(e[2], 0)

        # Momentum tail: Begin -> Continue* -> End(0)
        mom = seq[end_idx + 1 :]
        self.assertGreaterEqual(len(mom), 3)
        self.assertEqual(mom[0][0], 0)
        self.assertEqual(mom[0][1], wx_scroll.MOMENTUM_BEGIN)
        self.assertGreater(mom[0][2], 0)
        for e in mom[1:-1]:
            self.assertEqual(e[0], 0)
            self.assertEqual(e[1], wx_scroll.MOMENTUM_CONTINUE)
            self.assertGreater(e[2], 0)
        self.assertEqual(mom[-1], (0, wx_scroll.MOMENTUM_END, 0, 0))

    def test_down_without_momentum(self):
        seq = wx_scroll.build_scroll_sequence("down", pixels=300, momentum=False)
        self.assertEqual(sum(e[2] for e in seq), -300)
        self.assertEqual(sum(e[3] for e in seq), 0)
        self.assertTrue(all(e[1] == 0 for e in seq))
        self.assertEqual(seq[0][0], wx_scroll.SCROLL_PHASE_BEGAN)
        self.assertEqual(seq[-1], (wx_scroll.SCROLL_PHASE_ENDED, 0, 0, 0))
        self.assertTrue(all(e[2] < 0 for e in seq[:-1]))

    def test_horizontal_left_and_right(self):
        left = wx_scroll.build_scroll_sequence("left", pixels=120, momentum=False)
        right = wx_scroll.build_scroll_sequence("right", pixels=120, momentum=True)
        self.assertEqual(sum(e[2] for e in left), 0)
        self.assertEqual(sum(e[3] for e in left), 120)
        self.assertEqual(sum(e[2] for e in right), 0)
        self.assertEqual(sum(e[3] for e in right), -120)

    def test_small_pixels_edge_cases(self):
        for px in (1, 5, 15, 39):
            seq = wx_scroll.build_scroll_sequence("up", pixels=px, momentum=True)
            self.assertEqual(sum(e[2] for e in seq), px)
            self.assertEqual(seq[0][0], wx_scroll.SCROLL_PHASE_BEGAN)
            self.assertEqual(seq[-1], (wx_scroll.SCROLL_PHASE_ENDED, 0, 0, 0))
            self.assertTrue(all(e[2] > 0 for e in seq[:-1]))

    def test_pixel_sequence_and_auto_mode(self):
        seq = wx_scroll.build_pixel_sequence("down", pixels=480)
        self.assertEqual(len(seq), 10)
        self.assertEqual(sum(e[2] for e in seq), -480)
        self.assertTrue(all(e[0] == 0 and e[1] == 0 for e in seq))

        self.assertEqual(wx_scroll.choose_scroll_mode("auto", "chat", 600.0, 900.0), "trackpad")
        self.assertEqual(wx_scroll.choose_scroll_mode("auto", "list", 210.0, 900.0), "pixel")
        self.assertEqual(wx_scroll.choose_scroll_mode("auto", "chat", 210.0, 900.0), "pixel")
        self.assertEqual(wx_scroll.choose_scroll_mode("trackpad", "list", 210.0, 900.0), "trackpad")

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            wx_scroll.build_scroll_sequence("diagonal", pixels=100)
        with self.assertRaises(ValueError):
            wx_scroll.build_scroll_sequence("up", pixels=0)


class TestCoreGraphicsEventConstruction(unittest.TestCase):
    def test_cg_event_fields_and_location(self):
        src = wx_scroll.cg.CGEventSourceCreate(wx_scroll.CG_EVENT_SOURCE_HID_SYSTEM)
        try:
            ev = wx_scroll.create_scroll_cg_event(
                src,
                gx=640.5,
                gy=420.25,
                scroll_phase=wx_scroll.SCROLL_PHASE_CHANGED,
                momentum_phase=wx_scroll.MOMENTUM_NONE,
                dy=-18,
                dx=0,
                window_id=12345,
                lx=111.5,
                ly=289.25,
            )
            try:
                loc = wx_scroll.cg.CGEventGetLocation(ev)
                wloc = wx_scroll.cg.CGEventGetWindowLocation(ev)
                self.assertAlmostEqual(loc.x, 640.5, places=3)
                self.assertAlmostEqual(loc.y, 420.25, places=3)
                self.assertAlmostEqual(wloc.x, 111.5, places=3)
                self.assertAlmostEqual(wloc.y, 289.25, places=3)
                self.assertEqual(
                    wx_scroll.cg.CGEventGetIntegerValueField(ev, wx_scroll.FIELD_WINDOW_NUMBER),
                    12345,
                )
                self.assertEqual(
                    wx_scroll.cg.CGEventGetIntegerValueField(ev, wx_scroll.FIELD_SCROLL_IS_CONTINUOUS),
                    1,
                )
                self.assertEqual(
                    wx_scroll.cg.CGEventGetIntegerValueField(ev, wx_scroll.FIELD_SCROLL_PHASE),
                    wx_scroll.SCROLL_PHASE_CHANGED,
                )
                self.assertEqual(
                    wx_scroll.cg.CGEventGetIntegerValueField(ev, wx_scroll.FIELD_SCROLL_MOMENTUM_PHASE),
                    wx_scroll.MOMENTUM_NONE,
                )
                self.assertEqual(
                    wx_scroll.cg.CGEventGetIntegerValueField(ev, wx_scroll.FIELD_SCROLL_POINT_DELTA_1),
                    -18,
                )
                self.assertAlmostEqual(
                    wx_scroll.cg.CGEventGetDoubleValueField(ev, wx_scroll.FIELD_SCROLL_FIXED_DELTA_1),
                    -1.8,
                    places=2,
                )
            finally:
                wx_scroll.cf.CFRelease(ev)
        finally:
            if src:
                wx_scroll.cf.CFRelease(src)

    def test_dispatch_scroll_creates_real_cg_events(self):
        seq = wx_scroll.build_scroll_sequence("up", pixels=480, momentum=True)
        self.assertEqual(len(seq), 40)
        posted = []

        def fake_post(pid, ev):
            posted.append((
                pid,
                wx_scroll.cg.CGEventGetIntegerValueField(ev, wx_scroll.FIELD_SCROLL_PHASE),
                wx_scroll.cg.CGEventGetIntegerValueField(ev, wx_scroll.FIELD_SCROLL_MOMENTUM_PHASE),
                wx_scroll.cg.CGEventGetIntegerValueField(ev, wx_scroll.FIELD_SCROLL_POINT_DELTA_1),
                wx_scroll.cg.CGEventGetIntegerValueField(ev, wx_scroll.FIELD_SCROLL_IS_CONTINUOUS),
            ))

        with mock.patch.object(wx_scroll.cg, "CGEventPostToPid", side_effect=fake_post):
            elapsed = wx_scroll.dispatch_scroll(4242, 600.0, 400.0, seq, duration=0.05)

        self.assertGreaterEqual(elapsed, 0.0)
        self.assertEqual(len(posted), 40)
        self.assertTrue(all(row[0] == 4242 and row[4] == 1 for row in posted))
        self.assertEqual(sum(row[3] for row in posted), 480)


class TestCoordinatesAndCLI(unittest.TestCase):
    FRAME = {"x": 529.0, "y": 131.0, "width": 914.0, "height": 638.0}

    def test_pane_presets(self):
        cx, cy = wx_scroll.resolve_target_point(self.FRAME, pane="chat")
        self.assertGreater(cx, self.FRAME["x"] + self.FRAME["width"] * 0.42)
        self.assertLess(cx, self.FRAME["x"] + self.FRAME["width"])
        self.assertGreater(cy, self.FRAME["y"] + 56)
        self.assertLess(cy, self.FRAME["y"] + self.FRAME["height"] - 100)

        lx, ly = wx_scroll.resolve_target_point(self.FRAME, pane="list")
        self.assertAlmostEqual(lx, self.FRAME["x"] + 210.0)
        self.assertAlmostEqual(ly, self.FRAME["y"] + 638.0 * 0.5)

        mx, my = wx_scroll.resolve_target_point(self.FRAME, pane="center")
        self.assertAlmostEqual(mx, self.FRAME["x"] + 457.0)
        self.assertAlmostEqual(my, self.FRAME["y"] + 319.0)

    def test_coord_spaces(self):
        self.assertEqual(
            wx_scroll.resolve_target_point(self.FRAME, x=300, y=200, coord_space="local-pt"),
            (829.0, 331.0),
        )
        self.assertEqual(
            wx_scroll.resolve_target_point(self.FRAME, x=300, y=200, coord_space="global-pt"),
            (300.0, 200.0),
        )
        self.assertEqual(
            wx_scroll.resolve_target_point(
                self.FRAME, x=420, y=800, coord_space="screenshot-px", scale=2.0
            ),
            (529.0 + 210.0, 131.0 + 400.0),
        )

    def test_dry_run_cli(self):
        script = os.path.join(SCRIPTS_DIR, "wx_scroll.py")
        proc = subprocess.run(
            [
                sys.executable,
                script,
                "up",
                "--pixels",
                "480",
                "--pid",
                "99999",
                "--x",
                "500",
                "--y",
                "400",
                "--coord-space",
                "global-pt",
                "--dry-run",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["ok"])
        self.assertTrue(data["dry_run"])
        self.assertEqual(data["total_dy"], 480)
        self.assertEqual(data["target"], {"x": 500.0, "y": 400.0})
        self.assertGreaterEqual(data["events"], 30)

    def test_error_paths(self):
        with mock.patch.object(wx_scroll, "find_wechat_window", return_value=None):
            res, code = wx_scroll.scroll_window("up", dry_run=False)
        self.assertEqual(code, 1)
        self.assertEqual(res["error"], "wechat_main_window_not_found")

        fake_win = {"pid": 4242, "window_id": 123, "frame": self.FRAME}
        with mock.patch.object(wx_scroll, "find_wechat_window", return_value=fake_win), \
             mock.patch.object(wx_scroll, "can_post_events", return_value=False):
            res, code = wx_scroll.scroll_window("up", dry_run=False)
        self.assertEqual(code, 6)
        self.assertEqual(res["error"], "post_event_access_denied")

        with mock.patch.object(wx_scroll, "find_wechat_window", return_value=fake_win), \
             mock.patch.object(wx_scroll, "can_post_events", return_value=True), \
             mock.patch.object(wx_scroll, "wait_ime", side_effect=TimeoutError(["DoubaoIme"])):
            res, code = wx_scroll.scroll_window("up", dry_run=False)
        self.assertEqual(code, 5)
        self.assertEqual(res["error"], "user_typing")

    def test_cli_usage_exit_2(self):
        script = os.path.join(SCRIPTS_DIR, "wx_scroll.py")
        for args in ([], ["up", "--x", "100"], ["up", "--pixels", "0"]):
            proc = subprocess.run([sys.executable, script] + args, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)


class TestWxFindScrollIntegration(unittest.TestCase):
    def test_choose_scroll_backend(self):
        with mock.patch.object(wx_scroll, "can_post_events", return_value=True):
            self.assertEqual(wx_find.choose_scroll_backend("auto"), "trackpad")
        with mock.patch.object(wx_scroll, "can_post_events", return_value=False):
            self.assertEqual(wx_find.choose_scroll_backend("auto"), "cua")
        self.assertEqual(wx_find.choose_scroll_backend("cua"), "cua")
        self.assertEqual(wx_find.choose_scroll_backend("trackpad"), "trackpad")

    def test_scroll_list_routes_to_trackpad_and_cua(self):
        frame = {"x": 100.0, "y": 50.0, "width": 900.0, "height": 600.0}
        with mock.patch.object(wx_find, "wait_ime") as m_wait, \
             mock.patch.object(wx_scroll, "scroll_window", return_value=({"ok": True}, 0)) as m_sw:
            wx_find.scroll_list("trackpad", 4242, 123, frame, 420, 800, 2.0, "down", 280, 5)
            m_wait.assert_called_once()
            m_sw.assert_called_once_with(
                "down",
                pixels=280,
                x=420,
                y=800,
                coord_space="screenshot-px",
                scale=2.0,
                pid=4242,
                window_id=123,
                window_frame=frame,
                mode="pixel",
                duration=0.32,
                momentum=False,
                wait_for_ime=False,
            )

        with mock.patch.object(wx_find, "cua", return_value={"ok": True}) as m_cua:
            wx_find.scroll_list("cua", 4242, 123, frame, 420, 800, 2.0, "down", 280, 5)
            m_cua.assert_called_once_with(
                "scroll",
                {"pid": 4242, "window_id": 123, "x": 420, "y": 800, "direction": "down", "amount": 5},
            )


if __name__ == "__main__":
    unittest.main()
