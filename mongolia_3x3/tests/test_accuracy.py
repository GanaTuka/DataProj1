"""Regression tests use synthetic backend responses, never actual game predictions."""
import json
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from basket3x3.store import Store
from basket3x3.inference import Sampling,sampling_times,frame_packet,analyze_possession,validate_response
from basket3x3.review import csv_text,read_csv,queue,validate_bundle
from basket3x3.evaluation import add_reference,evaluate
from basket3x3.analytics import tactic_summary


class AccuracyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.s=Store(self.root/'db')
        self.game=dict(id='g',title='Fixture',team='MGL',opponent='POL',roster=[],roster_pending=True,duration_s=30,video_path=str(self.root/'video.mp4'))
        self.s.add_game(self.game)
        self.p=dict(id='001',start_s=5.,end_s=15.,action='isolation',ending='unknown',complete=None,points=None,status='draft',annotator='human')
        self.s.save('g','possession',self.p)
        self.clip=self.root/'clip.mp4';self.clip.write_bytes(b'fixture')

    def tearDown(self):self.s.close();self.tmp.cleanup()
    def proposal(self,value='on_ball_screen',**kwargs):
        return dict(kind='possession',record_id='001',field_name='primary_action',suggested_value=value,evidence_start_s=6.,evidence_end_s=12.,observable_evidence='Synthetic test evidence, not game video analysis',alternative_label=None,uncertainty_reason='',needs_review=True,**kwargs)
    def backend(self,first,second=None):
        class Fake:
            version='synthetic-test-backend/v1';supports_video=True;max_video_seconds=60
            def analyze(_,request):
                return {'suggestions':first if request['pass_number']==1 else second or []}
        return Fake()
    def run_fake(self,first,second=None):
        with patch('basket3x3.inference.review_clip',return_value=self.clip):
            return analyze_possession(self.s,'g','001',backend=self.backend(first,second))

    def test_no_backend_no_labels_and_blocked_audit(self):
        with patch.dict('os.environ',{'BASKET3X3_BACKEND':''}):
            with self.assertRaisesRegex(ValueError,'No inference backend'):analyze_possession(self.s,'g','001')
        self.assertEqual(self.s.records('g','possession')[0]['revision'],1)
        self.assertEqual(self.s.audit_rows('analysis_runs','g')[0]['status'],'blocked')
        self.assertEqual(self.s.audit_rows('analysis_runs','g')[0]['executed_calls'],[])

    def test_two_pass_disagreement_preserves_human_and_legacy(self):
        row=dict(self.p,status='verified',complete=True,points=1,ending='made_basket')
        self.s.save('g','possession',row,1)
        raw=self.s.db.execute('SELECT payload FROM records').fetchone()[0]
        first=self.proposal();first['alternative_label']='isolation'
        second=self.proposal('isolation',candidate_evidence=[dict(label='on_ball_screen',evidence='',missing_evidence='No screen usage established'),dict(label='isolation',evidence='Fixture independent attack',missing_evidence='')])
        result=self.run_fake([first],[second])
        self.assertEqual(result['model_disagreements'],1)
        self.assertEqual(self.s.db.execute('SELECT payload FROM records').fetchone()[0],raw)
        self.assertTrue(all(s['needs_review'] and s['disagreement'] for s in self.s.suggestions('g')))
        self.assertTrue(any(f['reason']=='Model disagreement' for q in queue(self.s,'g') for f in q['flags']))
        self.assertEqual(self.s.suggestions('g')[0]['original_value'],'isolation')
        self.assertEqual(self.s.suggestions('g')[0]['evidence']['method'],'video_model')

    def test_uncertainty_forces_unknown(self):
        p=self.proposal();p.update(uncertainty_reason='Screen falls between frames',alternative_label='isolation')
        rows={('possession','001'):self.p}
        out=validate_response(dict(suggestions=[p]),rows,2,18,1)
        self.assertEqual(out[0]['suggested_value'],'unknown')
        p['record_id']='fabricated'
        with self.assertRaises(ValueError):validate_response(dict(suggestions=[p]),rows,2,18,1)

    def test_bad_second_pass_and_bad_batch_are_atomic(self):
        p=self.proposal();p['alternative_label']='isolation'
        with self.assertRaisesRegex(ValueError,'both candidate'):self.run_fake([p],[self.proposal()])
        self.assertEqual(self.s.suggestions('g'),[])
        bad=self.proposal();bad.update(field_name='dribble_move',suggested_value='unsupported')
        with self.assertRaises(ValueError):self.run_fake([self.proposal(),bad])
        self.assertEqual(self.s.suggestions('g'),[])
        self.assertEqual(self.s.records('g','possession')[0]['revision'],1)

    def test_field_accept_edit_reject_unknown_audit(self):
        seq=self.s.add_suggestion('g','possession','001','primary_action','on_ball_screen',5,15,'ai','Test evidence','AI')
        self.s.review_field('g','possession','001','primary_action','accepted',5,15,'human','Test review',1,seq)
        row=self.s.records('g','possession')[0]
        self.assertEqual(row['legacy_action'],'isolation');self.assertEqual(row['action'],'on_ball_screen');self.assertEqual(row['primary_action'],'on_ball_screen')
        self.assertEqual(row['status'],'draft')
        self.s.review_field('g','possession','001','dribble_move','edited',5,15,'human','Test review',2,edited_value='pull_back_dribble')
        self.assertFalse(any(f['field']=='primary_action' for q in queue(self.s,'g') for f in q['flags']))
        self.s.review_field('g','possession','001','primary_action','kept_unknown',5,15,'human','Occluded',3)
        self.assertEqual(self.s.records('g','possession')[0]['primary_action'],'unknown')
        seq=self.s.add_suggestion('g','possession','001','points',2,5,15,'ai','Test','AI')
        self.s.review_field('g','possession','001','points','rejected',5,15,'human','Unsupported',4,seq)
        self.assertIsNone(self.s.records('g','possession')[0]['points'])
        self.assertEqual(len(self.s.export('g')['field_review_history']),4)
        self.assertEqual(len(self.s.export('g')['suggestion_history']),2)

    def test_sampling_caps_and_temporal_order(self):
        cfg=Sampling(max_frames=100)
        times=sampling_times(2,18,cfg,[10])
        self.assertEqual(times,sorted(set(times)))
        self.assertIn(2,times);self.assertIn(18,times)
        self.assertGreater(sum(9.25<=t<=10.75 for t in times),10)
        with self.assertRaisesRegex(ValueError,'limit'):sampling_times(0,500,cfg)
        with self.assertRaises(ValueError):sampling_times(2,18,cfg,[100])

    @unittest.skipUnless(importlib.util.find_spec('cv2'),'OpenCV not installed')
    def test_frame_pipeline_executes_with_timestamps(self):
        import cv2
        import numpy as np
        video=self.root/'real_fixture.avi';writer=cv2.VideoWriter(str(video),cv2.VideoWriter_fourcc(*'MJPG'),20,(64,64))
        for i in range(40):writer.write(np.full((64,64,3),i*5,dtype=np.uint8))
        writer.release()
        media=frame_packet(video,0,1.9,Sampling(),[1],out=self.root/'frames')
        self.assertFalse(media['semantic_inference'])
        self.assertEqual([f['timestamp_s'] for f in media['frames']],sorted(f['timestamp_s'] for f in media['frames']))
        self.assertTrue(all(Path(f['path']).is_file() for f in media['frames']))

    def test_metrics_counts_unknowns_and_split_leakage(self):
        self.run_fake([self.proposal('unknown')])
        seq=self.s.suggestions('g')[0]['seq']
        add_reference(self.s,'g','possession','001','primary_action','isolation','clear isolation','held_out','human',5,15,'Fixture reference',seq)
        report=evaluate(self.s);m=report['fields']['primary_action']
        self.assertEqual(m['evaluated_count'],1);self.assertEqual(m['unknown_fraction'],1)
        self.assertEqual(m['confusion_matrix']['isolation']['unknown'],1)
        isolation=next(c for c in m['per_class'] if c['label']=='isolation')
        self.assertEqual(isolation['support'],1);self.assertEqual(isolation['recall'],0);self.assertIsNone(isolation['precision'])
        self.assertEqual(evaluate(self.s,'tuning')['reference_count'],0)
        with self.assertRaisesRegex(ValueError,'leakage'):
            add_reference(self.s,'g','possession','001','primary_action','isolation','clear isolation','tuning','human',5,15,'Fixture reference',seq)
        with self.assertRaisesRegex(ValueError,'frozen'):
            add_reference(self.s,'g','possession','001','primary_action','isolation','clear isolation','held_out','human',5,15,'Fixture reference',None)

    def test_legacy_csv_and_independent_stepback(self):
        path=self.root/'p.csv';path.write_text(csv_text([self.p],'possession'))
        row=read_csv(path,'possession')[0]
        self.assertIsNone(row['complete']);self.assertIsNone(row['points']);self.assertEqual(row['action'],'isolation')
        shot=dict(id='s01',possession_id='001',video_s=10,player='unknown',value=None,zone='unknown',shot_type='pull_up',dribble_move='step_back',pressure='unknown',result='unknown',status='draft',annotator='human')
        self.s.save('g','shot',shot)
        self.assertFalse(any(i['field']=='mechanics' for i in validate_bundle(self.game,[self.p],[shot])))
        shot['shot_type']='catch_and_shoot'
        self.assertTrue(any(i['field']=='mechanics' for i in validate_bundle(self.game,[self.p],[shot])))
        replay=dict(self.p,status='verified',complete=True,points=1,ending='made_basket',live_status='replay')
        self.assertEqual(tactic_summary([replay]),[])

    def test_additive_database_tables_preserve_payload(self):
        before=self.s.db.execute('SELECT payload,revision FROM records').fetchall()
        self.s.close();self.s=Store(self.root/'db')
        self.assertEqual(self.s.db.execute('SELECT payload,revision FROM records').fetchall(),before)

    def test_changed_annotation_during_inference_rejects_proposals(self):
        outer=self
        class Backend:
            version='synthetic-concurrency-test';supports_video=True;max_video_seconds=60
            def analyze(_,request):
                row=outer.s.records('g','possession')[0]
                row['notes']='Concurrent human change'
                outer.s.save('g','possession',row,row['revision'])
                return {'suggestions':[outer.proposal()] if request['pass_number']==1 else []}
        with patch('basket3x3.inference.review_clip',return_value=self.clip):
            with self.assertRaisesRegex(ValueError,'changed during inference'):
                analyze_possession(self.s,'g','001',backend=Backend())
        self.assertEqual(self.s.suggestions('g'),[])
        self.assertEqual(self.s.records('g','possession')[0]['notes'],'Concurrent human change')

    def test_frame_backend_localizes_before_dense_analysis(self):
        calls=[];outer=self
        class Backend:
            version='synthetic-frame-test';supports_video=False;max_frames=192
            def locate(_,request):
                calls.append('locate')
                return {'events':[{'timestamp_s':10.,'event':'possible gather'}]}
            def analyze(_,request):
                calls.append('analyze')
                return {'suggestions':[outer.proposal()] if request['pass_number']==1 else []}
        packet=dict(type='frames',frames=[],cut_hints=[])
        with patch('basket3x3.inference.frame_packet',return_value=packet) as frames,patch('basket3x3.inference.review_clip',return_value=self.clip):
            result=analyze_possession(self.s,'g','001',backend=Backend())
            self.assertEqual(frames.call_count,3)
            self.assertIn(10.,frames.call_args.args[4])
        self.assertEqual(calls,['locate','analyze','analyze'])
        self.assertEqual(result['evidence_method'],'timestamped_frame_model')

    def test_additive_csv_roundtrip_and_no_unknown_to_false(self):
        from basket3x3.review import import_csvs,backup
        row=dict(self.p,primary_action='isolation',action_sequence='',dribble_move='unknown',score_before=None,score_after=None,live_status='unknown',replay_of='',notes='')
        self.s.save('g','possession',row,1)
        pp=self.root/'possessions.csv';sp=self.root/'shots.csv'
        pp.write_text(csv_text([self.s.records('g','possession')[0]],'possession'))
        sp.write_text(csv_text([],'shot'))
        with patch('basket3x3.review.backup',side_effect=lambda st,files:backup(st,files,self.root/'backups')):
            result=import_csvs(self.s,'g',pp,sp)
        self.assertEqual(result['unchanged'],1)
        self.assertFalse(any(i['level']=='error' for i in result['issues']))
        self.assertIsNone(self.s.records('g','possession')[0]['complete'])

    def test_reject_preserves_existing_field_confirmation(self):
        self.s.review_field('g','possession','001','primary_action','confirmed',5,15,'human','Test',1)
        seq=self.s.add_suggestion('g','possession','001','primary_action','on_ball_screen',5,15,'ai','Test','AI')
        self.s.review_field('g','possession','001','primary_action','rejected',5,15,'human','Unsupported',1,seq)
        self.assertEqual(self.s.field_reviews('g')[0]['status'],'confirmed')
        self.assertEqual(self.s.export('g')['field_review_history'][-1]['status'],'rejected')


if __name__=='__main__':unittest.main()
