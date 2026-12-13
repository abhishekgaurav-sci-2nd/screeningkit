"""Model downloads are verified: a wrong or corrupted file is never kept or used, and a bad file on disk is fetched again."""
import hashlib
import os
import shutil
import tempfile
import threading
import unittest

from ai.shared.config import AISettings
from ai.shared.models import model_path


class ModelDownloadTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="models-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.settings = AISettings(data_dir=self.dir)
        self.source = os.path.join(self.dir, "source.bin")
        with open(self.source, "wb") as fh:
            fh.write(b"model-bytes-" * 2000)
        self.url = "file://" + self.source
        self.good = hashlib.sha256(open(self.source, "rb").read()).hexdigest()

    def parts(self):
        return [n for n in os.listdir(os.path.join(self.dir, "models")) if n.endswith(".part")]

    def test_a_matching_download_is_kept(self):
        path = model_path("m.bin", self.url, self.settings, sha256=self.good)
        self.assertEqual(open(path, "rb").read(), open(self.source, "rb").read())
        self.assertEqual(self.parts(), [])

    def test_a_download_that_does_not_match_is_refused_and_not_kept(self):
        with self.assertRaises(RuntimeError) as bad:
            model_path("m.bin", self.url, self.settings, sha256="0" * 64)
        self.assertIn("SHA-256", str(bad.exception))
        self.assertFalse(os.path.exists(os.path.join(self.dir, "models", "m.bin")))
        self.assertEqual(self.parts(), [])

    def test_a_corrupted_file_on_disk_is_fetched_again(self):
        path = model_path("m.bin", self.url, self.settings, sha256=self.good)
        with open(path, "wb") as fh:
            fh.write(b"<html>an error page</html>" * 10)
        again = model_path("m.bin", self.url, self.settings, sha256=self.good)
        self.assertEqual(hashlib.sha256(open(again, "rb").read()).hexdigest(), self.good)

    def test_six_simultaneous_first_requests_all_succeed(self):
        errors, paths = [], []

        def go():
            try:
                paths.append(model_path("m.bin", self.url, self.settings, sha256=self.good))
            except Exception as exc:
                errors.append(repr(exc))
        threads = [threading.Thread(target=go) for _ in range(6)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(errors, [])
        self.assertEqual(len(set(paths)), 1)


if __name__ == "__main__":
    unittest.main()
