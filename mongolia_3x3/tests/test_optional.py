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

class TeamFrameCacheTests(unittest.TestCase):
    def test_new_team_color_or_generation_has_separate_overlay(self):
        from basket3x3.team_frames import cache_path
        cfg=dict(source_sha256='video',detector_sha256='weights',registration={'kit_colors':{'team':'blue'}})
        original=cache_path('a',cfg)
        self.assertNotEqual(original,cache_path('b',cfg))
        cfg['registration']['kit_colors']['team']='white'
        self.assertNotEqual(original,cache_path('a',cfg))

    def test_blank_non_court_frame_cannot_produce_player_proposals(self):
        from unittest.mock import Mock
        import numpy as np
        from basket3x3.team_frames import detect
        model=Mock()
        self.assertEqual(detect(model,np.zeros((180,320,3),dtype=np.uint8),'blue'),[])
        model.predict.assert_not_called()

    def test_attack_clips_require_matching_source_and_interval(self):
        import json
        from basket3x3.attack_video import MANIFEST, attacks
        source = json.loads(MANIFEST.read_text())['source_sha256']
        self.assertEqual(attacks({'source_sha256': source, 'interval': [140,150]}), [(144,147.5)])
        self.assertEqual(attacks({'source_sha256': 'other', 'interval': [0,2000]}), [])
