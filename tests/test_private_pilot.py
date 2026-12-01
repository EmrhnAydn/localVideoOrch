from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.check_private_pilot import access_result


class PilotAccessCheck(unittest.TestCase):
    def test_distinguishes_denial_from_a_missing_or_unreachable_target(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "synthetic"
            self.assertEqual(access_result(Path.open, path), "unverified")
            path.write_bytes(b"synthetic")
            self.assertEqual(access_result(lambda file: file.open("rb"), path), "accessible")

        def denied(_):
            raise PermissionError("Access denied")

        def unavailable(_):
            raise TimeoutError("Pipe busy")

        self.assertEqual(access_result(denied, path), "denied")
        self.assertEqual(access_result(unavailable, path), "unverified")
