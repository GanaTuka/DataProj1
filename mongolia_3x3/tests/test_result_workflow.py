"""Offline regressions for saved observations, wider context and batch editing."""
import json
import unittest
from unittest.mock import patch
from basket3x3.categories import snapshot,save_categories
from basket3x3.backends.gemini import convert_response,GeminiRequestError
from basket3x3.backends.gemini_schema import response_schema
from basket3x3.drafts import parse_drafts
from basket3x3.match_analysis import run_match
from basket3x3.result_review import batch_save,recover
from basket3x3.result_review import observations
import test_match_analysis as fixture
from test_match_analysis import event,output


class ResultTests(unittest.TestCase):
    setUp=fixture.MatchTests.setUp
    tearDown=fixture.MatchTests.tearDown
    setUpBase=fixture.MatchTests.setUpBase
    tearDownBase=fixture.MatchTests.tearDownBase
    plan=fixture.MatchTests.plan

    def test_three_windows_retained_control_and_two_shots(self):
        self.backend.propose.side_effect=[output(event(10,20,after=True,shots=[17])),
            output(event(15,35,before=True,after=True,shots=[17,32])),
            output(event(30,38,before=True,shots=[32]))]
        job=run_match(self.s,self.plan(),self.backend)
        self.assertEqual(job['status'],'completed')
        p,=self.s.records('pol','possession')
        self.assertEqual((p['start_s'],p['end_s']),(10,38))
        self.assertEqual(len(p['boundary_evidence']),2)
        self.assertEqual([(s['video_s'],s['possession_id']) for s in sorted(self.s.records('pol','shot'),key=lambda s:s['video_s'])],[(17,p['id']),(32,p['id'])])

    def test_overlapping_intervals_with_different_control_transitions(self):
        self.backend.propose.side_effect=[output(event(12,19)),output(event(15.5,21)),output()]
        run_match(self.s,self.plan(),self.backend)
        self.assertEqual(len(self.s.records('pol','possession')),2)

    def test_retry_failed_boundary_only(self):
        self.backend.propose.side_effect=[output(event(8,12,obscured=True)),output(),output(),
            GeminiRequestError('Mock timeout',{'exception_type':'ReadTimeout'}),output(event(4,12))]
        job=run_match(self.s,self.plan(1),self.backend)
        self.assertEqual(job['extras'][0]['interval'],[0,22])
        job=run_match(self.s,self.plan(2),self.backend,extension_index=0)
        self.assertEqual(job['extras'][0]['status'],'completed')
        self.assertEqual(self.backend.propose.call_count,5)
        self.assertEqual(self.s.records('pol','possession')[0]['start_s'],4)

    def test_config_snapshot_schema_and_unknown(self):
        self.backend.propose.return_value=output(event(2,12))
        save_categories(self.s,[dict(field='primary_action',label='isolation',description='Test description',enabled=False)])
        job=run_match(self.s,self.plan(),self.backend,first_clips=1)
        self.assertEqual(job['clips'][0]['status'],'completed')
        req=self.backend.propose.call_args.args[0]
        self.assertNotIn('isolation',req['field_options']['primary_action'])
        categories=snapshot(self.s)
        self.assertEqual(req['category_definitions'],categories['definitions'])
        schema=response_schema('initial',categories=req['category_definitions'])
        variants=schema['properties']['possessions']['items']['properties']['fields']['items']['anyOf']
        opts=next(v['properties']['suggested_value']['enum'] for v in variants if v['properties']['field_name']['enum']==['primary_action'])
        self.assertNotIn('isolation',opts)
        p,=self.s.records('pol','possession')
        self.assertEqual(p['primary_action'],'unknown')
        self.assertEqual(self.s.audit_rows('analysis_runs','pol')[-1]['categories'],categories)

    def test_chronological_moves_and_original_timestamps(self):
        raw=output(event(1,8))
        raw['possessions'][0]['dribble_sequence']=[dict(move='crossover',video_s=2),dict(move='step_back',video_s=6)]
        result=convert_response(raw,'initial',100,10)
        items,skips=parse_drafts(result,self.game,100,110)
        self.assertFalse(skips)
        self.assertEqual(items[0]['record']['dribble_sequence'][-1]['video_s'],106)
        for value in ['none_observed','unknown','other']:
            result['possessions'][0]['fields'][2]['suggested_value']=value
            result['possessions'][0]['dribble_sequence']=[]
            items,skips=parse_drafts(result,self.game,100,110)
            self.assertFalse(skips)
            self.assertEqual(items[0]['fields'][2]['suggested_value'],value)

    def test_recover_without_overwriting_and_batch_by_id(self):
        self.backend.propose.return_value=output(event(2,5),event(11,18))
        run_match(self.s,self.plan(),self.backend,first_clips=1)
        rows=sorted(self.s.records('pol','possession'),key=lambda r:-r['start_s'])
        changes=[('possession',r['id'],r['revision'],{'ending':value}) for r,value in zip(rows,['turnover','made_basket'])]
        batch_save(self.s,'pol',changes)
        with self.s.db:self.s.db.execute('DELETE FROM suggestions')
        self.assertGreater(recover(self.s,'pol'),0)
        self.assertEqual(recover(self.s,'pol'),0)
        saved=observations(self.s,'pol')
        for r in self.s.records('pol','possession'):
            self.assertEqual(r['ending'],'turnover' if r['start_s']==11 else 'made_basket')
            self.assertEqual(saved['possession',r['id']]['primary_action']['evidence_start_s'],r['start_s'])
        self.assertEqual(self.backend.propose.call_count,1)

    def test_legacy_invalid_ending_keeps_observed_shot(self):
        p=event(2,12,shots=[10])
        p['fields'].append(dict(p['fields'][0],field_name='ending',suggested_value='missed'))
        items,skipped=parse_drafts(output(p),self.game,0,20)
        self.assertFalse(skipped)
        ending=next(s for s in items[0]['fields'] if s['field_name']=='ending')
        self.assertEqual((ending['suggested_value'],ending['candidate_label']),('unknown','missed'))
        self.assertEqual(items[1]['record']['video_s'],10)

    def test_joint_boundary_and_release_changes_and_historical_category(self):
        self.backend.propose.return_value=output(event(2,15,shots=[13]))
        run_match(self.s,self.plan(),self.backend,first_clips=1)
        p,=self.s.records('pol','possession')
        s,=self.s.records('pol','shot')
        save_categories(self.s,[dict(field='primary_action',label='isolation',description='Disabled',enabled=False)])
        batch_save(self.s,'pol',[('possession',p['id'],1,{'end_s':10}),('shot',s['id'],1,{'video_s':9})])
        parent,=self.s.records('pol','possession')
        self.assertEqual((parent['primary_action'],parent['end_s']),('isolation',10))
        with self.assertRaises(ValueError):batch_save(self.s,'pol',[('possession',p['id'],1,{'ending':'turnover'})])
