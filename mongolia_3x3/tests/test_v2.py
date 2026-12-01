import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from basket3x3.analytics import populations
from basket3x3.evaluation import detection_metrics
from basket3x3.reconciliation import attempt_evidence, match_score_updates, reconcile_scores
from basket3x3.scenes import camera_segments, scan_match, tracking_intervals
from basket3x3.scoreboard import scoring_candidates
from basket3x3.store import Store


class EvidenceTests(unittest.TestCase):
    def test_cut_and_gap_do_not_join_tracks(self):
        rows=[(0,20,'completed',{'cuts':[{'time_s':19.5}]}),(20,40,'completed',{'cuts':[]}),
              (40,60,'failed',{}),(60,80,'completed',{'cuts':[]})]
        seg=camera_segments(rows)
        self.assertEqual(seg,[[0,19.5],[19.5,40],[60,80]])
        p=dict(id='p',team='M',tracking_window=[15,25],start_s=15,end_s=25)
        intervals=list(tracking_intervals(seg,[p,dict(p,id='opp',team='P')],[[22,24]],'M'))
        self.assertEqual([(r['possession_id'],r['start_s'],r['end_s']) for r in intervals],[('p',15,19.5)])

    def test_flight_over_cut_and_distinct_second_attempt(self):
        shot=dict(id='s',video_s=19,result='unknown')
        obs=[dict(kind='shot',id='s',field='zone',value='outside_arc',evidence_start_s=18,evidence_end_s=19),
             dict(kind='shot',id='s',field='result',value='missed',evidence_start_s=22,evidence_end_s=23),
             dict(kind='shot',id='putback',field='result',value='made',evidence_start_s=23,evidence_end_s=24)]
        fields=attempt_evidence(shot,obs)
        self.assertEqual(fields[1]['observations'][0]['end_s'],23)
        self.assertEqual(len(fields[1]['observations']),1)
        self.assertFalse(fields[1]['disagreement'])
        self.assertEqual(shot['result'],'unknown')
        self.assertTrue(attempt_evidence(dict(shot,result='made'),obs)[1]['disagreement'])

    def test_delayed_score_and_misread(self):
        values=[0,0,8,0,1,1,None]
        changes=scoring_candidates([dict(video_s=t+20,fields={'team_score':{'value':v}}) for t,v in enumerate(values)])
        self.assertEqual(len(changes),1)
        event=dict(score_before=0,score_after=1,scoreboard_s=24.25,evidence_start_s=18,evidence_end_s=23,
                   attempt_id='a',possession_id='p')
        linked=match_score_updates(changes,[event])
        self.assertEqual(linked[0]['attempt_id'],'a')
        self.assertEqual(linked[0]['evidence_interval'],[18,23])
        self.assertNotIn('attempt_id',match_score_updates(changes,[event,event])[0])

    def test_missed_ft_replay_and_wrong_team(self):
        p=dict(id='p',team='M')
        a=dict(id='a',possession_id='p',result='missed',attempt_kind='free_throw',status='draft')
        event=dict(scoreboard_s=24,points=2,attempt_id='a',possession_id='p')
        issue=lambda p,a:reconcile_scores([event],[p],[a],'M')[0]['issue']
        self.assertIn('disagree',issue(p,a))
        self.assertIn('replay',issue(p,dict(a,live_status='replay')))
        self.assertIn('opponent',issue(dict(p,team='P'),a))
        counts=populations([a,dict(a,id='b',status='verified',result='unknown'),dict(a,id='c',live_status='replay')],[p],'M')
        self.assertEqual(sorted(counts.values()),[1,1,1])

    def test_disjoint_reference_matching(self):
        a=dict(id='a',video_s=19.1,result='made',team='P')
        p=dict(match_id='g',interval=[10,25],predictions=[a,dict(a,id='dup')],
               reference_attempts=[dict(video_s=19,result='made',team='M',matches=['a','dup']),
                                   dict(video_s=20,result='missed',matches=[])])
        m=detection_metrics([p])
        self.assertEqual((m['true_positive'],m['false_positive'],m['false_negative'],m['duplicates'],m['wrong_team']),(1,1,1,1,1))
        with self.assertRaises(ValueError):detection_metrics([p,p])
        p['reference_attempts'][1]['matches']=['a']
        with self.assertRaises(ValueError):detection_metrics([p])

    def test_checkpoint_resume_and_old_database(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'db';source=Path(d)/'video';source.write_bytes(b'fixture')
            s=Store(path)
            s.add_game(dict(id='g',team='M',opponent='P',roster_pending=True,roster=[],title='game',duration_s=70,video_path=str(source)))
            with s.db:
                s.db.execute('DROP TABLE scene_windows_v1')
                s.db.execute("INSERT INTO analysis_runs(game_id,payload) VALUES ('g',?)",(json.dumps(dict(workflow='film_score_links',attempt_id='stable')),))
            s.close()
            from basket3x3.review import backup
            with patch('basket3x3.review.backup',side_effect=lambda st:backup(st,root=Path(d)/'backups')):
                s=Store(path);s.close();s=Store(path)
            self.addCleanup(s.close)
            self.assertEqual(len(list((Path(d)/'backups').glob('*/project.sqlite'))),1)
            with patch('basket3x3.scenes.inspect_video',return_value={'duration_s':70}),patch('basket3x3.frame_manifest.probe',return_value={'time_base':'1/1000'}),patch('subprocess.check_output',side_effect=lambda cmd,**kw:'70' if cmd[0]=='ffprobe' else 'ffmpeg'),patch('basket3x3.scenes.scan_window',side_effect=[dict(samples=120,cuts=[]),ValueError('decode interrupted'),dict(samples=20,cuts=[])]) as scan:
                with self.assertRaisesRegex(ValueError,'interrupted'):scan_match(s,'g')
                self.assertEqual(scan_match(s,'g')['processed_this_run'],1)
                self.assertEqual(scan_match(s,'g')['processed_this_run'],0)
                self.assertEqual(scan.call_count,3)
            self.assertEqual(s.audit_rows('analysis_runs','g')[0]['attempt_id'],'stable')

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

    def test_identical_source_split_and_distinct_match_scoped_evidence(self):
        from basket3x3.frame_manifest import manifest
        from basket3x3.passages import freeze,submit_reference
        with tempfile.TemporaryDirectory() as d:
            source=Path(d)/'video';source.write_bytes(b'same source')
            s=Store(Path(d)/'db');self.addCleanup(s.close)
            for gid in ('a','b'):
                s.add_game(dict(id=gid,team='M',opponent='P',roster_pending=True,roster=[],title='game',duration_s=30,video_path=str(source)))
            with patch('basket3x3.frame_manifest.probe',return_value={}):
                self.assertEqual(manifest(s,'a')['split'],manifest(s,'b')['split'])
            key=freeze(s,'a',10,15)
            self.assertEqual(key,freeze(s,'a',10,15))
            self.assertNotEqual(key,freeze(s,'b',10,15))
            self.assertTrue(submit_reference(s,'a',key,'observer',[]))
            self.assertFalse(submit_reference(s,'a',key,'observer',[]))
            self.assertTrue(submit_reference(s,'a',key,'observer two',[]))
            with self.assertRaises(ValueError):submit_reference(s,'b',key,'observer',[])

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
