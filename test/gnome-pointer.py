"""Exercise the actual portal callbacks without a desktop session or physical input."""
import runpy
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

gi = Mock()
with patch.dict("sys.modules", {"gi": gi, "gi.repository": gi.repository}):
    portal = runpy.run_path(str(Path(__file__).parents[1] / "app/gnome-portal.py"))


class FrameTest(unittest.TestCase):
    def setUp(self):
        self.desktop = object.__new__(portal["Desktop"])
        self.desktop.sample = None
        self.desktop.origin = (0, 0)
        self.desktop.size = (2, 1)
        self.desktop.cursor = (1, 0)

    def push(self, pixels, meta=None):
        sample = Mock()
        caps = sample.get_caps().get_structure()
        caps.get_value.side_effect = {"width": 2, "height": 1}.get
        data = sample.get_buffer()
        data.get_size.return_value = len(pixels)
        data.extract_dup.return_value = pixels
        portal["GstVideo"].buffer_get_video_region_of_interest_meta_id.return_value = meta
        self.desktop.update(sample, 3)

    def test_cursor_only_update_preserves_pixels(self):
        self.push(b"")
        self.assertIsNone(self.desktop.sample)
        self.push(b"abcdefgh")
        self.push(b"", Mock(x=1, y=0))
        self.assertEqual(self.desktop.observed, 3)
        self.assertEqual(self.desktop.frame({})[1], b"abcdefgh")
        self.push(b"12345678")
        self.assertEqual(self.desktop.frame({})[1], b"12345678")

    def test_incomplete_frame_is_rejected(self):
        self.push(b"abc")
        with self.assertRaises(RuntimeError):
            self.desktop.frame({})


class PointerTest(unittest.TestCase):
    request = {"x": 320, "y": 100, "button": "left", "count": 1}

    def setUp(self):
        self.desktop = d = object.__new__(portal["Desktop"])
        d.cursor = (320, 100)
        d.observed = 1
        d.origin = (0, 0)
        d.size = (800, 600)
        d.node = 1
        d.stopping = False
        d.notify = Mock()
        d.activity = portal["Activity"]()
        self.done, self.fail = Mock(), Mock()
        self.time = 2
        clock = patch("time.monotonic", side_effect=lambda: self.time)
        clock.start()
        self.addCleanup(clock.stop)
        d.after_move(self.request, self.done, self.fail)
        self.check = portal["GLib"].timeout_add.call_args.args[1]
        d.notify.reset_mock()

    def sample(self, x, when):
        frame = Mock()
        frame.get_caps().get_structure().get_value.side_effect = {"width":800,"height":600}.get
        meta = None if x is None else Mock(x=x, y=100)
        portal["GstVideo"].buffer_get_video_region_of_interest_meta_id.return_value = meta
        self.desktop.update(frame, when)

    def test_delayed(self):
        self.sample(320, 1.99)
        self.assertTrue(self.check())
        self.done.assert_not_called()
        self.sample(320, 2.1)
        self.assertFalse(self.check())
        self.done.assert_called_once()
        self.desktop.click(self.request)
        self.assertEqual(self.desktop.notify.call_count, 2)

    def test_no_metadata(self):
        self.sample(None, 2.1)
        self.time = 2.4
        self.assertFalse(self.check())
        self.fail.assert_called_once()
        self.done.assert_not_called()
        with self.assertRaises(RuntimeError):
            self.desktop.click(self.request)
        self.desktop.notify.assert_not_called()

    def test_moved_after_confirmation(self):
        self.sample(320, 2.1)
        self.assertFalse(self.check())
        self.sample(321, 2.2)
        with self.assertRaises(RuntimeError):
            self.desktop.click(self.request)
        self.desktop.notify.assert_not_called()

    def test_stopped(self):
        self.desktop.stopping = True
        self.sample(320, 2.1)
        self.assertFalse(self.check())
        self.done.assert_not_called()
        with self.assertRaises(RuntimeError):
            self.desktop.click(self.request)
        self.desktop.notify.assert_not_called()



class HidpiPointerTest(unittest.TestCase):
    def setUp(self):
        self.desktop = d = object.__new__(portal["Desktop"])
        d.cursor = None
        d.observed = 0
        d.origin = (0, 0)
        d.size = (1440, 960)
        d.node = 1
        d.stopping = False
        d.notify = Mock()
        d.activity = portal["Activity"]()
        d.sample = self._scaled_sample()
        self.done, self.fail = Mock(), Mock()
        self.time = 2.0
        clock = patch("time.monotonic", side_effect=lambda: self.time)
        clock.start()
        self.addCleanup(clock.stop)
        portal["GLib"].timeout_add.reset_mock()

    def _scaled_sample(self):
        sample = Mock()
        sample.get_caps().get_structure().get_value.side_effect = {
            "width": 2880,
            "height": 1920,
        }.get
        return sample

    def _frame(self, meta, when):
        frame = self._scaled_sample()
        portal["GstVideo"].buffer_get_video_region_of_interest_meta_id.return_value = meta
        self.desktop.update(frame, when)

    def test_hidpi_uses_relative_motion_for_scaled_displays(self):
        d = self.desktop
        d.cursor = (100.5, 200.5)
        d.after_move({"x": 1200, "y": 800}, self.done, self.fail)
        d.notify.assert_called_once_with(
            "NotifyPointerMotion", "(oa{sv}dd)", 1099.5, 599.5
        )
        check = portal["GLib"].timeout_add.call_args.args[1]
        self._frame(Mock(x=2400, y=1600), 2.1)
        self.assertFalse(check())
        self.done.assert_called_once()
        d.click({"x": 1200, "y": 800, "button": "left", "count": 1})

    def test_hidpi_initial_move_waits_for_confirmed_cursor_before_delta(self):
        d = self.desktop
        d.after_move({"x": 1200, "y": 800}, self.done, self.fail)
        # First pass only asks GNOME for an initial position; no delta yet.
        d.notify.assert_called_once_with(
            "NotifyPointerMotionAbsolute", "(oa{sv}udd)", 1, 0.0, 0.0
        )
        check = portal["GLib"].timeout_add.call_args.args[1]
        self.assertTrue(check())
        self.assertEqual(d.notify.call_count, 1)
        self.done.assert_not_called()

        # Once GNOME confirms cursor metadata at origin, send the relative move.
        self._frame(Mock(x=0, y=0), 2.05)
        self.time = 2.06
        self.assertTrue(check())
        self.assertEqual(d.notify.call_count, 2)
        d.notify.assert_called_with("NotifyPointerMotion", "(oa{sv}dd)", 1200.0, 800.0)
        self.done.assert_not_called()

        # Target must be confirmed by a fresh frame after the second request.
        self.assertTrue(check())
        self.done.assert_not_called()
        self._frame(Mock(x=2400, y=1600), 2.15)
        self.assertFalse(check())
        self.done.assert_called_once()
        d.click({"x": 1200, "y": 800, "button": "left", "count": 1})

    def test_hidpi_initial_move_fails_without_cursor_metadata(self):
        d = self.desktop
        d.after_move({"x": 1200, "y": 800}, self.done, self.fail)
        check = portal["GLib"].timeout_add.call_args.args[1]
        self._frame(None, 2.1)
        self.time = 2.4
        self.assertFalse(check())
        self.fail.assert_called_once()
        self.done.assert_not_called()
        d.notify.assert_called_once_with(
            "NotifyPointerMotionAbsolute", "(oa{sv}udd)", 1, 0.0, 0.0
        )
        with self.assertRaises(RuntimeError):
            d.click({"x": 1200, "y": 800, "button": "left", "count": 1})
        self.assertEqual(d.notify.call_count, 1)

    def test_hidpi_initial_move_rejects_off_target_metadata(self):
        d = self.desktop
        d.after_move({"x": 1200, "y": 800}, self.done, self.fail)
        check = portal["GLib"].timeout_add.call_args.args[1]
        # Cursor landed away from origin, so no relative delta may be computed.
        self._frame(Mock(x=800, y=600), 2.1)
        self.time = 2.4
        self.assertFalse(check())
        self.fail.assert_called_once()
        self.done.assert_not_called()
        d.notify.assert_called_once_with(
            "NotifyPointerMotionAbsolute", "(oa{sv}udd)", 1, 0.0, 0.0
        )
        with self.assertRaises(RuntimeError):
            d.click({"x": 1200, "y": 800, "button": "left", "count": 1})
        with self.assertRaises(RuntimeError):
            d.click({"x": 400, "y": 300, "button": "left", "count": 1})
        self.assertEqual(d.notify.call_count, 1)

    def test_hidpi_initial_move_stops_before_second_step(self):
        d = self.desktop
        d.after_move({"x": 1200, "y": 800}, self.done, self.fail)
        check = portal["GLib"].timeout_add.call_args.args[1]
        d.stopping = True
        self._frame(Mock(x=0, y=0), 2.1)
        self.assertFalse(check())
        self.done.assert_not_called()
        d.notify.assert_called_once_with(
            "NotifyPointerMotionAbsolute", "(oa{sv}udd)", 1, 0.0, 0.0
        )
        with self.assertRaises(RuntimeError):
            d.click({"x": 1200, "y": 800, "button": "left", "count": 1})
        with self.assertRaises(RuntimeError):
            d.click({"x": 0, "y": 0, "button": "left", "count": 1})
        self.assertEqual(d.notify.call_count, 1)

    def test_hidpi_initial_move_to_origin_finishes_without_extra_motion(self):
        d = self.desktop
        d.after_move({"x": 0, "y": 0}, self.done, self.fail)
        check = portal["GLib"].timeout_add.call_args.args[1]
        self._frame(Mock(x=0, y=0), 2.1)
        self.assertFalse(check())
        self.done.assert_called_once()
        d.notify.assert_called_once_with(
            "NotifyPointerMotionAbsolute", "(oa{sv}udd)", 1, 0.0, 0.0
        )
        d.click({"x": 0, "y": 0, "button": "left", "count": 1})
        self.assertEqual(d.notify.call_count, 3)


if __name__ == "__main__":
    unittest.main()
