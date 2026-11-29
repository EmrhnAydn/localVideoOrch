import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from adapters.videoturko import verify_media


class MediaCheck(unittest.TestCase):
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
