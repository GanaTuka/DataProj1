"""Optional integration checks; skipped when UI/video dependencies are absent."""
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from basket3x3.store import Store
from basket3x3.demo import seed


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

    @unittest.skipUnless(importlib.util.find_spec("streamlit"), "Streamlit not installed")
    def test_dashboard_edit_and_persist(self):
        from streamlit.testing.v1 import AppTest
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d)/"test.sqlite")
            store = Store(path); seed(store); store.close()
            with patch.dict(os.environ, {"BASKET3X3_DB": path}):
                app = AppTest.from_file(str(Path(__file__).resolve().parents[1]/"app.py"), default_timeout=30).run()
                self.assertFalse(app.exception)
                app.radio(key="workspace").set_value("Review").run()
                app.toggle(key="more_review_DEMO_SYNTHETIC").set_value(True).run()
                app.selectbox(key="p_select").select("p001").run()
                app.text_area(key="p_DEMO_SYNTHETIC_p001_notes").set_value("reviewed in UI")
                next(b for b in app.button if b.label == "Save possession").click().run()
                self.assertFalse(app.exception)
                app.radio(key="review_kind_DEMO_SYNTHETIC").set_value("Shots").run()
                app.selectbox(key="s_select").select("s001").run()
                app.text_area(key="s_DEMO_SYNTHETIC_s001_notes").set_value("reviewed shot")
                next(b for b in app.button if b.label == "Save shot").click().run()
                self.assertFalse(app.exception)
            store = Store(path)
            try:
                self.assertEqual(store.records("DEMO_SYNTHETIC", "possession")[0]["revision"], 2)
                self.assertEqual(store.records("DEMO_SYNTHETIC", "shot")[0]["notes"], "reviewed shot")
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
