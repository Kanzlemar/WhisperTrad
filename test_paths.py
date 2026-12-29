# Tests for the paths module. Pure stdlib, no runtime deps.
import os
import sys
import unittest
from unittest import mock

import paths


class PathResolutionTest(unittest.TestCase):
    def setUp(self):
        self._saved_user_root = os.environ.pop(
            "WHISPERTRAD_USER_ROOT", None)

    def tearDown(self):
        if self._saved_user_root is not None:
            os.environ["WHISPERTRAD_USER_ROOT"] = self._saved_user_root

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

    def test_user_root_env_redirects_writable_paths(self):
        """WHISPERTRAD_USER_ROOT moves user data off the source tree."""
        source = os.path.dirname(os.path.abspath(paths.__file__))
        user_root = os.path.abspath(
            os.path.join("C:", os.sep, "Users", "kevin", "WhisperTradData"))
        with mock.patch.dict(
                os.environ, {"WHISPERTRAD_USER_ROOT": user_root}):
            p = paths.resolve_paths(root_dir=None, frozen=False)
        self.assertEqual(p.root, source)
        self.assertEqual(p.user_root, user_root)
        self.assertEqual(p.settings_file,
                         os.path.join(user_root, "settings.json"))
        self.assertEqual(p.wav_scratch,
                         os.path.join(user_root, "_tmp.wav"))
        self.assertEqual(p.log_path, os.path.join(user_root, "app.log"))
        self.assertEqual(p.build_stamp_file,
                         os.path.join(user_root, "build.json"))
        self.assertEqual(p.user_models_dir,
                         os.path.join(user_root, "models"))
        self.assertEqual(p.app_icon_file,
                         os.path.join(source, "assets", "whispertrad.ico"))
        self.assertEqual(p.models_dir, os.path.join(source, ".models"))

    def test_blank_user_root_env_keeps_dev_layout(self):
        """Whitespace-only WHISPERTRAD_USER_ROOT counts as unset."""
        source = os.path.dirname(os.path.abspath(paths.__file__))
        with mock.patch.dict(os.environ, {"WHISPERTRAD_USER_ROOT": "   "}):
            p = paths.resolve_paths(root_dir=None, frozen=False)
        self.assertEqual(p.root, source)
        self.assertEqual(p.user_root, source)
        self.assertEqual(p.settings_file,
                         os.path.join(source, "settings.json"))
        self.assertEqual(p.user_models_dir,
                         os.path.join(source, ".models"))

    def test_unset_user_root_env_keeps_dev_layout(self):
        """With the env var unset, dev paths are unchanged (.models)."""
        source = os.path.dirname(os.path.abspath(paths.__file__))
        env = {k: v for k, v in os.environ.items()
               if k != "WHISPERTRAD_USER_ROOT"}
        with mock.patch.dict(os.environ, env, clear=True):
            p = paths.resolve_paths(root_dir=None, frozen=False)
        self.assertEqual(p.root, source)
        self.assertEqual(p.user_root, source)
        self.assertEqual(p.settings_file,
                         os.path.join(source, "settings.json"))
        self.assertEqual(p.wav_scratch, os.path.join(source, "_tmp.wav"))
        self.assertEqual(p.log_path, os.path.join(source, "app.log"))
        self.assertEqual(p.build_stamp_file,
                         os.path.join(source, "build.json"))
        self.assertEqual(p.app_icon_file,
                         os.path.join(source, "assets", "whispertrad.ico"))
        self.assertEqual(p.models_dir, os.path.join(source, ".models"))
        self.assertEqual(p.user_models_dir,
                         os.path.join(source, ".models"))

    def test_frozen_ignores_user_root_env(self):
        """A frozen build keeps user data beside the exe, ignoring the env."""
        meipass = os.path.join("C:", os.sep, "pkg", "_internal")
        exe_dir = os.path.join("C:", os.sep, "pkg")
        user_root = os.path.join("C:", os.sep, "Users", "kevin", "WhisperTrad")
        with mock.patch.dict(
                os.environ, {"WHISPERTRAD_USER_ROOT": user_root}), \
                mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch.object(sys, "_MEIPASS", meipass, create=True), \
                mock.patch.object(
                    sys, "executable",
                    os.path.join(exe_dir, "WhisperTrad.exe"), create=True):
            p = paths.resolve_paths()
        self.assertEqual(p.root, meipass)
        self.assertEqual(p.user_root, exe_dir)
        self.assertEqual(p.settings_file,
                         os.path.join(exe_dir, "settings.json"))
        self.assertEqual(p.user_models_dir,
                         os.path.join(exe_dir, "models"))

    def test_explicit_root_dir_ignores_user_root_env(self):
        """An explicit root_dir anchor pins both roots, ignoring the env."""
        fake = os.path.join("C:", os.sep, "whispertrad")
        user_root = os.path.join("C:", os.sep, "Users", "kevin", "WhisperTrad")
        with mock.patch.dict(
                os.environ, {"WHISPERTRAD_USER_ROOT": user_root}):
            p = paths.resolve_paths(root_dir=fake, frozen=False)
        self.assertEqual(p.root, fake)
        self.assertEqual(p.user_root, fake)
        self.assertEqual(p.settings_file,
                         os.path.join(fake, "settings.json"))
        self.assertEqual(p.user_models_dir,
                         os.path.join(fake, ".models"))


if __name__ == "__main__":
    unittest.main()
