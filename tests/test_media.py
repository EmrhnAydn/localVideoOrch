import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from adapters.videoturko import configure_native_engine, verify_media


class MediaCheck(unittest.TestCase):
    def test_native_frame_profiles_follow_selected_engine(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            patched = root / "engine" / "bin"
            patched.mkdir(parents=True)
            (patched / "ampere-backend.sha256").touch()
            stock = root / "engine" / "stock_cuda12" / "bin"
            (root / "engine" / "secili_motor.json").write_text(
                json.dumps({"bin": "engine/stock_cuda12/bin"}), encoding="utf-8-sig")
            env = {"VT_ROOT": temp}
            self.assertEqual(configure_native_engine(env, 209), stock)
            self.assertNotIn("VT_IKI_ASAMA", env)
            for frames in range(39, 210, 17):
                with self.subTest(frames=frames):
                    env = {"VT_ROOT": temp, "VT_ENGINE_BIN": str(patched), "VT_CHUNK_MB": "32"}
                    self.assertEqual(configure_native_engine(env, frames), patched)
                    self.assertEqual(env["VT_CHUNK_MB"], "32")
                    self.assertEqual(env.get("VT_IKI_ASAMA"), "1" if frames > 39 else None)
                    self.assertEqual(env.get("SD_ATTN_HEAD_QKV"), "1" if frames > 39 else None)
                    budget = "3.25" if frames in (158, 175, 192) else "3.5"
                    self.assertEqual(env.get("VT_MAX_VRAM"), budget if frames > 39 else None)
                    self.assertEqual(env.get("SD_VAE_BLOCK_SPLIT"), "2" if frames > 39 else None)

    def test_decoded_frames_and_audio_evidence(self):
        cases = [
            (39, True, "", True),
            (38, True, "", False),
            ("N/A", True, "", False),
            (39, False, "", False),
            (39, True, "damaged packet", False),
        ]
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            for count, audio, diagnostic, passed in cases:
                with self.subTest(count=count, audio=audio, diagnostic=diagnostic):
                    streams = [{"codec_type": "video", "width": 640, "height": 384,
                                "nb_read_frames": str(count)}]
                    if audio:
                        streams.append({"codec_type": "audio"})
                    result = subprocess.CompletedProcess([], 0, json.dumps({"streams": streams}), diagnostic)
                    with patch("adapters.videoturko.subprocess.run", return_value=result) as probe:
                        if passed:
                            verify_media("ffprobe", directory / "video.avi", 39, directory)
                        else:
                            with self.assertRaisesRegex(RuntimeError, "media-check.json"):
                                verify_media("ffprobe", directory / "video.avi", 39, directory)
                    self.assertIn("-count_frames", probe.call_args.args[0])
                    report = json.loads((directory / "media-check.json").read_text())
                    self.assertEqual(report["passed"], passed)
                    self.assertEqual(report["streams"], streams)
