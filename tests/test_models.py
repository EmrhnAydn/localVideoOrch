import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from adapters.model_inventory import inspect_models, native_model_dir


class ModelInventory(unittest.TestCase):
    def test_detects_missing_truncated_and_same_length_corruption(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            manifest = folder / "manifest.json"
            manifest.write_text(json.dumps({"dosyalar": [{
                "hedef": "weights", "boyut": 3, "sha256": hashlib.sha256(b"abc").hexdigest()
            }]}))
            weights = folder / "weights"
            for data, verify, status, passed in [
                (None, False, "missing", False), (b"a", True, "size_mismatch", False),
                (b"bad", False, "size_match", True), (b"bad", True, "hash_mismatch", False),
                (b"abc", True, "verified", True),
            ]:
                with self.subTest(status=status):
                    if data is not None:
                        weights.write_bytes(data)
                    result = inspect_models(manifest, folder, verify)
                    self.assertEqual(result["files"][0]["status"], status)
                    self.assertEqual(result["passed"], passed)

    def test_native_directory_precedence(self):
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp)
            env = {"VT_ROOT": str(project / "installation")}
            self.assertEqual(native_model_dir(project, env), project / "installation/model")
            (project / "models").mkdir()
            self.assertEqual(native_model_dir(project, env), project / "models")
            env["VT_MODEL_DIR"] = str(project / "external")
            self.assertEqual(native_model_dir(project, env), project / "external")
