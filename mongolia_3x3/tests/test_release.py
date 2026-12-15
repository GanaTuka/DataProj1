import unittest

from basket3x3.release import estimate, focus


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self.pose = dict(shot='s', run='r', source='v', anchor=10., frames=[])
        self.obs = dict(shot='s', run='r', source='v', track=3, frames=[])
        self.decision = {'shooter':3}
        for i in range(3):
            player = dict(track=3, side='team', box=[0,0,40,100],
                          joints=[[20,60,.9]]*9+[[20,35,.9]]*2)
            frame = dict(frame_index=i, time_s=10.+.04*i)
            self.pose['frames'].append(dict(frame,people=[player]))
            self.obs['frames'].append(dict(frame,balls=[dict(x=20,y=35-i*13,r=6)]))

    def test_rising_ball_and_occlusion(self):
        result = estimate(self.pose,self.decision,self.obs)
        self.assertTrue(result['wrist_at_end'])
        self.assertEqual([p['frame_index'] for p in result['points']],[0,1,2])
        self.pose['frames'][-1]['people'] = []
        self.assertFalse(estimate(self.pose,self.decision,self.obs)['wrist_at_end'])

    def test_no_guess(self):
        self.assertFalse(focus(self.pose,{}))
        for change in (dict(run='another'),dict(track=4),dict(frames=[])):
            self.assertIsNone(estimate(self.pose,self.decision,dict(self.obs,**change)))
        self.obs['frames'][2]['time_s'] += 1
        self.assertIsNone(estimate(self.pose,self.decision,self.obs))

    def test_static_or_distant_object(self):
        for f in self.obs['frames']:
            f['balls'][0]['x'] = 90
        self.assertIsNone(estimate(self.pose,self.decision,self.obs))
        for f in self.obs['frames']:
            f['balls'][0].update(x=20,y=35)
        self.assertIsNone(estimate(self.pose,self.decision,self.obs))

    def test_persistent_background_does_not_support_release(self):
        self.obs['frames'][1]['balls'][0]['persistent'] = True
        self.assertIsNone(estimate(self.pose,self.decision,self.obs))

    def test_adaptive_window_and_cache(self):
        from pathlib import Path
        from basket3x3.release import cache
        self.pose.update(roi=True,anchor=11)
        self.decision['motion']=dict(start=10.,peak=10.04,end=10.08,wrist=9)
        self.assertEqual(len(focus(self.pose,self.decision)),3)
        path=cache(Path('test'),self.pose,'weights',self.decision)
        self.decision['motion']['start']=10.04
        self.assertNotEqual(path,cache(Path('test'),self.pose,'weights',self.decision))
        self.assertEqual(len(focus(self.pose,self.decision)),2)
