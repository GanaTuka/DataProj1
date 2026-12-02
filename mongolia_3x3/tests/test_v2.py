import unittest
from unittest.mock import patch
from basket3x3.evaluation import detection_metrics

class EvidenceTests(unittest.TestCase):
    def test_disjoint_reference_matching(self):
        a=dict(id='a',video_s=19.1,result='made',team='P')
        p=dict(match_id='g',interval=[10,25],predictions=[a,dict(a,id='dup')],
               reference_attempts=[dict(video_s=19,result='made',team='M',matches=['a','dup']),
                                   dict(video_s=20,result='missed',matches=[])])
        m=detection_metrics([p])
        self.assertEqual((m['true_positive'],m['false_positive'],m['false_negative'],m['duplicates'],m['wrong_team']),(1,1,1,1,1))
        self.assertEqual(m['outcome_confusion'],{'made':{'made':1}})
        self.assertEqual((m['comparable_outcomes'],m['outcome_accuracy']),(1,1))
        with self.assertRaises(ValueError):detection_metrics([p,p])
        p['reference_attempts'][1]['matches']=['a']
        with self.assertRaises(ValueError):detection_metrics([p])

    def test_control_sequence_and_cut_with_ball_in_flight(self):
        from basket3x3.offline_events import reconstruct
        events=[]
        def add(t,k,**extra):
            events.append(dict(id=str(len(events)),time_s=t,kind=k,note='observed',**extra))
        add(15,'gain_control',team='M');add(17,'release',attempt_id='a')
        add(18,'outcome',attempt_id='a',result='missed');add(18.5,'offensive_rebound')
        add(19,'release',attempt_id='b');add(20,'cut');add(23,'outcome',attempt_id='b',result='made')
        add(24,'gain_control',team='P');add(26,'end_control',ending='turnover')
        add(27,'release',attempt_id='repeated',live_status='replay')
        result=reconstruct(events+[events[0]],'M','P',30)
        first,second=result['possessions']
        self.assertFalse(first['complete'])
        self.assertEqual([a['result'] for a in first['attempts']],['missed','made'])
        self.assertEqual((second['team'],second['ending'],second['attempts']),('P','turnover',[]))

    def test_track_votes_do_not_carry_across_an_id_switch(self):
        import numpy as np
        import pandas as pd
        from basket3x3.jerseys import team_votes
        from unittest.mock import MagicMock
        tracks=pd.DataFrame([dict(frame=i,track_id=i//3,x1=0,y1=0,x2=50,y2=80) for i in range(6)])
        capture=MagicMock()
        capture.read.return_value=True,np.zeros((100,100,3),dtype=np.uint8)
        with patch('cv2.VideoCapture',return_value=capture),patch('basket3x3.jerseys.kit_on_court',
             side_effect=[True,False]*3+[False,True]*3):
            self.assertEqual(team_votes('video',tracks,{'team':'blue','opponent':'white'}),{'team':[0],'opponent':[1]})

    def test_calibration_requires_independent_check_points(self):
        from basket3x3.calibration import fit_frame
        fixture=dict(image_size=[200,150],pts=100,segment='wide',
                     fit=[[0,0,0,0],[150,0,15,0],[150,110,15,11],[0,110,0,11]],
                     holdout=[[50,40,5,4],[80,70,8,7]])
        self.assertLess(fit_frame(fixture)['max_error_m'],1e-6)
        with self.assertRaises(ValueError):fit_frame(dict(fixture,holdout=fixture['fit'][:2]))
