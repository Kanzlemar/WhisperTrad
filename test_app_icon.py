# Tests for app_icon.py and tray/window icon wiring.
import os
import tempfile
import unittest
from unittest import mock

from PIL import Image

import app_icon
import whispertrad


class AppIconAssetsTest(unittest.TestCase):
    def test_bundled_ico_exists_with_all_expected_sizes(self):
        self.assertTrue(os.path.isfile(app_icon.DEFAULT_ICO_PATH))
        with Image.open(app_icon.DEFAULT_ICO_PATH) as ico:
            sizes = set(ico.info.get("sizes", ()))
        expected = {(sz, sz) for sz in app_icon.ICO_SIZES}
        self.assertTrue(expected.issubset(sizes))

    def test_render_app_icon_is_transparent_rgba(self):
        img = app_icon.render_app_icon(64)
        self.assertEqual(img.mode, "RGBA")
        self.assertEqual(img.size, (64, 64))
        # Outer corners must stay transparent for Windows 11 squircle edges.
        self.assertEqual(img.getpixel((0, 0))[3], 0)
        self.assertEqual(img.getpixel((63, 63))[3], 0)
        # Centre speech-bubble region must be opaque.
        self.assertEqual(img.getpixel((32, 32))[3], 255)

    def test_generate_ico_writes_multi_size_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "sub", "test.ico")
            written = app_icon.generate_ico(out, sizes=(16, 32, 64))
            self.assertEqual(written, out)
            self.assertTrue(os.path.isfile(out))
            with Image.open(out) as ico:
                self.assertEqual(set(ico.info.get("sizes", ())),
                                 {(16, 16), (32, 32), (64, 64)})

    def test_render_tray_icons_are_transparent_and_distinct(self):
        rendered = {
            st: app_icon.render_tray_icon(st, size=32)
            for st in ("idle", "recording", "processing",
                       "locked", "error", "paused")
        }
        for st, img in rendered.items():
            self.assertEqual(img.mode, "RGBA", st)
            self.assertEqual(img.size, (32, 32), st)
            self.assertEqual(img.getpixel((0, 0))[3], 0, st)
        # Every state must differ visually from idle (colour/fill/slash).
        idle_bytes = rendered["idle"].tobytes()
        for st in ("recording", "processing", "locked", "error", "paused"):
            self.assertNotEqual(rendered[st].tobytes(), idle_bytes, st)
        # Light taskbar idle icon must differ from dark taskbar idle icon.
        light_idle = app_icon.render_tray_icon(
            "idle", size=32, light_taskbar=True)
        self.assertNotEqual(light_idle.tobytes(), idle_bytes)


class TrayIconStateSyncTest(unittest.TestCase):
    def setUp(self):
        self._orig = (
            whispertrad._tray_icon,
            whispertrad._tray_icons,
            whispertrad._tray_state,
            whispertrad._controller,
            whispertrad._bubble,
        )
        self.fake_tray = mock.Mock()
        self.icons = {
            st: object()
            for st in ("idle", "recording", "processing",
                       "locked", "error", "paused")
        }
        whispertrad._tray_icon = self.fake_tray
        whispertrad._tray_icons = self.icons
        whispertrad._tray_state = "idle"
        whispertrad._controller = mock.Mock(paused=False)
        whispertrad._bubble = None

    def tearDown(self):
        (whispertrad._tray_icon,
         whispertrad._tray_icons,
         whispertrad._tray_state,
         whispertrad._controller,
         whispertrad._bubble) = self._orig

    def test_bubble_modes_switch_tray_icon_and_hide_restores(self):
        for mode in ("recording", "processing", "locked", "error"):
            whispertrad.bubble_mode(mode)
            self.assertIs(self.fake_tray.icon, self.icons[mode])
            self.assertEqual(whispertrad._tray_state, mode)

        whispertrad.bubble_mode("done", text="ok")
        self.assertIs(self.fake_tray.icon, self.icons["idle"])

        whispertrad.bubble_mode("recording")
        whispertrad._controller.paused = True
        whispertrad.bubble_hide()
        self.assertIs(self.fake_tray.icon, self.icons["paused"])


if __name__ == "__main__":
    unittest.main()
