# Tests for the paths module. Pure stdlib, no runtime deps.
import os
import sys
import unittest
from unittest import mock

import paths


class PathResolutionTest(unittest.TestCase):
    def test_all_resources_rooted_under_explicit_dir(self):
        """An explicit root dir anchors every runtime path beneath it."""
        fake = os.path.join("C:", os.sep, "whispertrad")
        p = paths.resolve_paths(root_dir=fake)
        self.assertEqual(p.root, fake)
        self.assertEqual(p.settings_file, os.path.join(fake, "settings.json"))
        self.assertEqual(p.wav_scratch, os.path.join(fake, "_tmp.wav"))
        self.assertEqual(p.log_path, os.path.join(fake, "app.log"))
        self.assertEqual(p.build_stamp_file, os.path.join(fake, "build.json"))
        self.assertEqual(p.app_icon_file, os.path.join(fake, "assets", "whispertrad.ico"))
        self.assertEqual(p.models_dir, os.path.join(fake, ".models"))
        self.assertEqual(p.user_models_dir, os.path.join(fake, ".models"))

    def test_convenience_functions_use_default_root(self):
        """The module-level helpers resolve against the same default root."""
        default = paths.resolve_paths().root
        self.assertEqual(paths.settings_file(), os.path.join(default, "settings.json"))
        self.assertEqual(paths.wav_scratch(), os.path.join(default, "_tmp.wav"))
        self.assertEqual(paths.log_path(), os.path.join(default, "app.log"))
        self.assertEqual(paths.models_dir(), os.path.join(default, ".models"))

    def test_dev_default_root_is_the_module_dir(self):
        """In development the root is the directory containing this module."""
        p = paths.resolve_paths(root_dir=None, frozen=False)
        self.assertEqual(p.root, os.path.dirname(os.path.abspath(paths.__file__)))

    def test_frozen_flag_selects_meipass_layout(self):
        """A frozen build sets the bundle root to sys._MEIPASS."""
        with mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch.object(sys, "_MEIPASS", os.path.join("C:", os.sep, "pkg", "_internal"), create=True):
            p = paths.resolve_paths()
        self.assertEqual(p.root, os.path.join("C:", os.sep, "pkg", "_internal"))

    def test_frozen_explicit_anchor_pins_both_roots(self):
        """An explicit root_dir pins both roots even when sys.frozen is set,
        but frozen=False still forces the dev models layout."""
        fake = os.path.join("C:", os.sep, "pkg")
        with mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch.object(sys, "_MEIPASS", os.path.join("C:", os.sep, "pkg", "_internal"), create=True):
            p = paths.resolve_paths(root_dir=fake)
            p_not_frozen = paths.resolve_paths(root_dir=fake, frozen=False)
        self.assertEqual(p.user_root, fake)
        self.assertEqual(p.root, fake)
        self.assertEqual(p.models_dir, os.path.join(fake, "model"))
        self.assertEqual(p_not_frozen.models_dir, os.path.join(fake, ".models"))

    def test_frozen_splits_user_root_from_bundle_root(self):
        """Frozen: settings/log/wav live next to the exe (writable),
        models live under the bundle root, and root points at the bundle."""
        meipass = os.path.join("C:", os.sep, "pkg", "_internal")
        exe_dir = os.path.join("C:", os.sep, "pkg")
        with mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch.object(sys, "_MEIPASS", meipass, create=True), \
                mock.patch.object(sys, "executable", os.path.join(exe_dir, "WhisperTrad.exe"), create=True):
            p = paths.resolve_paths()
        self.assertEqual(p.root, meipass)
        self.assertEqual(p.user_root, exe_dir)
        self.assertEqual(p.settings_file, os.path.join(exe_dir, "settings.json"))
        self.assertEqual(p.wav_scratch, os.path.join(exe_dir, "_tmp.wav"))
        self.assertEqual(p.log_path, os.path.join(exe_dir, "app.log"))
        # the build stamp is user-writable: beside the exe, not in the bundle
        self.assertEqual(p.build_stamp_file, os.path.join(exe_dir, "build.json"))
        self.assertEqual(p.models_dir, os.path.join(meipass, "model"))
        self.assertEqual(p.user_models_dir, os.path.join(exe_dir, "models"))

    def test_user_models_dir_is_bundle_root_in_dev(self):
        """In dev the writable models dir IS the bundle models dir (.models)."""
        fake = os.path.join("C:", os.sep, "whispertrad")
        self.assertEqual(paths.resolve_paths(root_dir=fake, frozen=False).models_dir,
                         paths.resolve_paths(root_dir=fake, frozen=False).user_models_dir)

    def test_frozen_flag_is_forced_off_in_dev(self):
        """Even with sys.frozen set, forcing frozen=False keeps the dev root."""
        fake = os.path.join("C:", os.sep, "pkg", "_internal")
        with mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch.object(sys, "_MEIPASS", fake, create=True):
            p = paths.resolve_paths(root_dir=None, frozen=False)
        self.assertEqual(p.root, os.path.dirname(os.path.abspath(paths.__file__)))


if __name__ == "__main__":
    unittest.main()
