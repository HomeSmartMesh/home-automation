import json
import tempfile
import unittest
from pathlib import Path

from app_release import app_release


class AppReleaseTest(unittest.TestCase):
    def test_reads_only_a_fitting_file(self):
        good = {"versionCode": 50, "versionName": "0.19.0", "file": "HomeApp-50.apk", "size": 3, "sha256": "a" * 64}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "version.json"
            self.assertIsNone(app_release(path))
            path.write_text(json.dumps({**good, "other": 1}))
            self.assertEqual(app_release(path), good)
            for change in ({"file": "../x.apk"}, {"file": 5}, {"sha256": "b"}, {"versionCode": "50"}, {"size": 0}):
                path.write_text(json.dumps({**good, **change}))
                self.assertIsNone(app_release(path))
            for text in ("", "[]", "null"):
                path.write_text(text)
                self.assertIsNone(app_release(path))


if __name__ == "__main__":
    unittest.main()
