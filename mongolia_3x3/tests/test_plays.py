import unittest
from basket3x3.plays import awarded,scoring
from basket3x3.evaluation import passage_metrics

class PlayTests(unittest.TestCase):
    p=dict(id="p",complete=True,points=None)
    def shot(self,id,result,value,**fields):
        return dict(id=id,possession_id='p',result=result,value=value,**fields)

    def test_field_goal_and_free_throws(self):
        lay=self.shot('lay','made',1,shot_type='layup',zone='near_basket')
        ft=self.shot('ft1','made',1,attempt_kind='free_throw')
        missed=self.shot('ft2','missed',1,attempt_kind='free_throw')
        self.assertEqual([awarded(s) for s in (lay,ft,missed)],[1,1,0])
        self.assertEqual(scoring(self.p,[lay,ft,missed,ft])['play_points'],2)
        self.assertEqual(scoring(self.p,[ft,dict(ft,id='ft2')])['play_points'],2)
        self.assertEqual(scoring(self.p,[lay,dict(ft,waved_off=True)])['play_points'],1)

    def test_second_chance_and_open_total(self):
        miss=self.shot('s1','missed',2,zone='outside_arc')
        made=self.shot('s2','made',2,zone='outside_arc')
        self.assertEqual(scoring(self.p,[miss,made])['play_points'],2)
        self.assertEqual(awarded(miss),0)
        self.assertIsNone(scoring(self.p,[])['play_points'])
        self.assertEqual(scoring(dict(self.p,ending='turnover'),[])['play_points'],0)
        incomplete=scoring(dict(self.p,complete=False),[made])
        self.assertEqual(incomplete['known_points'],2);self.assertIsNone(incomplete['play_points'])
        self.assertTrue(scoring(dict(self.p,points=1),[made])['scoring_conflict'])
        self.assertIsNone(awarded(dict(made,live_status='replay')))

    def test_frozen_passages_include_undetected_events(self):
        p=dict(reference_attempts=[dict(points=1,matches=[])],predictions=[])
        self.assertEqual(passage_metrics([p])['missed'],1)

    def test_frame_sample_uses_decoded_vfr_timestamp(self):
        from pathlib import Path
        import json,shutil,subprocess,tempfile
        from basket3x3.frame_manifest import probe,extract_sample
        if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):self.skipTest('FFmpeg unavailable')
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'vfr.mp4'
            subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','testsrc2=size=64x64:rate=10:duration=4',
                '-vf',"select='not(between(n,3,6))'",'-fps_mode','vfr','-threads','1',str(path)],check=True)
            stream=probe(path);stat=path.stat()
            data=dict(source=str(path),stream=stream,source_size=stat.st_size,source_mtime_ns=stat.st_mtime_ns,
                attempts=[dict(attempt_id='s',play_id='Play 1',camera_segment=None,release_s=.35,outcome_interval=None)])
            out=extract_sample(data,'s',Path(d)/'frames')
            release=json.loads((out/'manifest.json').read_text())['frames'][0]
            self.assertAlmostEqual(release['original_s'],.7)
            self.assertEqual(json.loads((out/'boxes.json').read_text())[0]['state'],'unlabeled')
