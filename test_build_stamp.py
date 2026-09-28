# Tests for the build fingerprint stamp.
#
# Every packaged build leaves a small JSON stamp (short commit hash, UTC
# build time, builder Python version) at the writable user root beside the
# exe, written by the packaging script. At startup the app logs it in the
# banner; dev runs have no stamp and say so. Reading is best-effort and can
# never break boot: an absent or corrupt stamp behaves like "dev".
import json
import os
import platform
import tempfile
import unittest
from datetime import datetime, timezone

import build_stamp


class WriteStampTest(unittest.TestCase):
    """The writer runs inside packaging/build.py; the git lookup is injected
    so tests never depend on real repo state."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.stamp_path = os.path.join(self._tmp.name, "build.json")

    def test_writes_commit_time_and_python_as_json(self):
        build_stamp.write_stamp(
            self.stamp_path,
            git_short_hash=lambda: "ab12cd3",
            now=datetime(2026, 8, 21, 21, 34, 56, tzinfo=timezone.utc))
        with open(self.stamp_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["commit"], "ab12cd3")
        self.assertEqual(data["built_utc"], "2026-08-21T21:34:56Z")
        self.assertEqual(data["python"], platform.python_version())

    def test_written_stamp_is_readable_by_read_stamp(self):
        build_stamp.write_stamp(
            self.stamp_path,
            git_short_hash=lambda: "deadbee",
            now=datetime(2026, 8, 22, 5, 0, 0, tzinfo=timezone.utc))
        data = build_stamp.read_stamp(self.stamp_path)
        self.assertEqual(data["commit"], "deadbee")

    def test_accepts_bundle_directory_instead_of_file(self):
        """packaging/build.py holds the bundle DIR, not the stamp file.

        Regression: the real build passed ``dist/WhisperTrad`` straight to
        write_stamp, which did ``open(dir, "w")`` -> PermissionError, and
        that surfaced only AFTER a ~20-minute PyInstaller run. A directory
        must be normalised to ``<dir>/build.json``.
        """
        data = build_stamp.write_stamp(
            self._tmp.name,
            git_short_hash=lambda: "cafe123",
            now=datetime(2026, 8, 22, 5, 0, 0, tzinfo=timezone.utc))
        expected = os.path.join(self._tmp.name, "build.json")
        self.assertTrue(os.path.isfile(expected))
        self.assertEqual(data["commit"], "cafe123")
        self.assertEqual(build_stamp.read_stamp(expected)["commit"],
                         "cafe123")

    def test_stamp_filename_matches_the_path_the_app_reads(self):
        """The writer's name must equal paths.build_stamp_file()'s basename.

        build.py and paths.py each referenced the stamp; when they disagree
        the app silently logs "dev run" for a genuine packaged build. Pin the
        two together so a rename cannot drift.
        """
        import paths
        self.assertEqual(build_stamp.STAMP_FILENAME,
                         os.path.basename(paths.build_stamp_file()))


class ReadStampTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def _path(self, name):
        return os.path.join(self._tmp.name, name)

    def test_missing_stamp_reads_as_none(self):
        self.assertIsNone(build_stamp.read_stamp(self._path("absent.json")))

    def test_corrupt_json_behaves_as_absent(self):
        p = self._path("corrupt.json")
        with open(p, "w", encoding="utf-8") as f:
            f.write("{not json at all")
        self.assertIsNone(build_stamp.read_stamp(p))

    def test_non_object_content_behaves_as_absent(self):
        p = self._path("list.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(["not", "a", "stamp"], f)
        self.assertIsNone(build_stamp.read_stamp(p))


class BannerLineTest(unittest.TestCase):
    """The startup banner line: hash+date when a stamp exists, dev wording
    when absent or unreadable — and never an exception."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def _stamp(self, payload):
        p = os.path.join(self._tmp.name, "build.json")
        with open(p, "w", encoding="utf-8") as f:
            if isinstance(payload, str):
                f.write(payload)
            else:
                json.dump(payload, f)
        return p

    def test_banner_contains_hash_and_date_when_stamp_exists(self):
        p = self._stamp({"commit": "ab12cd3",
                         "built_utc": "2026-08-21T21:34:56Z"})
        line = build_stamp.banner_line(p)
        self.assertIn("ab12cd3", line)
        self.assertIn("2026-08-21T21:34:56Z", line)
        self.assertTrue(line.startswith("build "))

    def test_banner_says_dev_when_stamp_is_absent(self):
        line = build_stamp.banner_line(
            os.path.join(self._tmp.name, "missing.json"))
        self.assertIn("dev", line.lower())
        # no "<hash> @ <date>" claim without a stamp
        self.assertRegex(line, r"^dev run")

    def test_corrupt_stamp_is_treated_as_dev_and_never_raises(self):
        line = build_stamp.banner_line(self._stamp("}}}broken"))
        self.assertIn("dev", line.lower())

    def test_partial_stamp_does_not_raise(self):
        p = self._stamp({"commit": "fffe001"})  # no built_utc
        line = build_stamp.banner_line(p)
        self.assertIn("fffe001", line)


if __name__ == "__main__":
    unittest.main()
