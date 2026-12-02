import importlib.util
import tempfile
import unittest
from pathlib import Path

class IntegrationTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("cv2"), "OpenCV not installed")
    def test_blue_jersey_requires_visible_court(self):
        import numpy as np
        from basket3x3.jerseys import blue_on_court
        frame = np.zeros((120, 120, 3), dtype=np.uint8)
        box = (40, 20, 60, 80)
        frame[32:50, 45:55] = (115, 190, 170)
        self.assertFalse(blue_on_court(frame, box))
        frame[80:90] = (0, 10, 150)
        self.assertTrue(blue_on_court(frame, box))
        frame[32:50, 45:55] = (0, 0, 210)
        self.assertFalse(blue_on_court(frame, box))

    @unittest.skipUnless(importlib.util.find_spec("cv2"), "OpenCV not installed")
    def test_video_metadata_and_frame(self):
        import cv2
        import numpy as np
        from basket3x3.video import inspect_video, frame_at
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"test.avi"
            writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10, (160,120))
            self.assertTrue(writer.isOpened())
            for i in range(20):
                writer.write(np.full((120,160,3), i*10, dtype=np.uint8))
            writer.release()
            meta = inspect_video(path)
            self.assertEqual(meta["frames"], 20)
            self.assertEqual(meta["duration_s"], 2)
            self.assertEqual(frame_at(path, 1).shape, (120,160,3))
