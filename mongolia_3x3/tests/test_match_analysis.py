"""All visual responses and video extraction are mocked; no paid API calls."""
from pathlib import Path
import unittest
from unittest.mock import Mock,patch
import test_gemini as fixtures
from basket3x3.match_analysis import intervals,prepare_match,run_match,get_job,checkpoint,retry_preview,remaining_gaps
from basket3x3.backends.gemini import GeminiRequestError,convert_response
from basket3x3.review import backup


def event(a,b,*,before=False,after=False,obscured=False,shots=()):
    def f(name,value):return dict(field_name=name,suggested_value=value,evidence_start_s=a,evidence_end_s=b,
        observable_evidence='MOCK continuous movement',alternative_label=None,uncertainty_reason='',needs_review=True)
    return dict(start_s=a,end_s=b,starts_before_clip=before,ends_after_clip=after,start_obscured=obscured,end_obscured=False,
        team_evidence='MOCK selected Mongolian team',live_status='live',observable_evidence='MOCK selected-team possession',
        fields=[f('primary_action','isolation'),f('action_sequence','MOCK dribble and finish'),f('dribble_move','unknown')],
        shots=[dict(video_s=t,observable_evidence='MOCK visible release',fields=[f('shot_type','pull_up'),f('dribble_move','unknown')]) for t in shots])


def output(*events):return dict(possessions=list(events),clip_observations='MOCK only')


class MatchTests(unittest.TestCase):
    setUpBase=fixtures.ProposalTests.setUp
    tearDownBase=fixtures.ProposalTests.tearDown
    def setUp(self):
        self.setUpBase();self.bounds=[0,20]
        def clip(path,a,b):self.bounds=[a,b];return self.clip
        self.patches=[patch('basket3x3.match_analysis.inspect_video',return_value={'duration_s':40}),
            patch('basket3x3.pilot.review_clip',side_effect=clip),
            patch('basket3x3.pilot.inspect_video',side_effect=lambda p:{'duration_s':self.bounds[1]-self.bounds[0]}),
            patch('basket3x3.match_analysis.backup',side_effect=lambda s:backup(s,root=self.root/'backups'))]
        for p in self.patches:p.start()
        self.backend=Mock(model='gemini-test',version='mock-v1',video_fps=4,request_timeout_ms=300000,
                          max_video_seconds=60,supports_video=True,last_metadata={})
        self.backend.propose.return_value=output()
    def tearDown(self):
        for p in reversed(self.patches):p.stop()
        self.tearDownBase()
    def plan(self,extra_limit=2):return prepare_match(self.s,'pol','gemini-test',4,300,extra_limit=extra_limit)

    def test_interval_coverage_and_request_preview(self):
        self.assertEqual(intervals(40),[[0,20],[15,35],[30,40]])
        self.assertEqual(intervals(20),[[0,20]])
        self.assertEqual(intervals(20.1),[[0,20],[15,20.1]])
        with self.assertRaises(ValueError):intervals(40,20,20)
        plan=self.plan();self.assertEqual(len(plan['intervals']),3)
        self.assertEqual(plan['duration_s'],40)
        self.assertEqual(plan['id'],prepare_match(self.s,'pol','gemini-test',4.0,300,20.0,5.0)['id'])
        self.backend.propose.assert_not_called()

    def test_adjacent_overlap_recovers_boundaries_and_deduplicates_shots(self):
        self.backend.propose.side_effect=[output(event(10,20,after=True,shots=[18])),
            output(event(15,27,before=True,shots=[18.1])),output()]
        job=run_match(self.s,self.plan(),self.backend)
        self.assertEqual(job['status'],'completed');self.assertEqual(self.backend.propose.call_count,3)
        ps=self.s.records('pol','possession');ss=self.s.records('pol','shot')
        self.assertEqual(len(ps),1);self.assertEqual(len(ss),1)
        self.assertEqual((ps[0]['start_s'],ps[0]['end_s']),(10,27))
        self.assertEqual(ss[0]['possession_id'],ps[0]['id'])
        self.assertTrue(ps[0]['ai_boundaries']['end_known'])
        self.assertEqual(job['unresolved_boundaries'],[])
        self.assertEqual(job['extra_attempts'],0)
        self.assertEqual(self.s.game('pol')['duration_s'],40)
        audits=self.s.audit_rows('analysis_runs','pol')
        self.assertEqual(audits[1]['returned_response']['possessions'][0]['start_s'],15)
        self.assertEqual(audits[1]['executed_call_details'][0]['request_timeout_ms'],300000)
        self.assertEqual(audits[1]['executed_call_details'][0]['effective_video_fps'],4)

    def test_partial_test_resume_and_human_edit_preservation(self):
        self.backend.propose.side_effect=[output(event(10,20,after=True,shots=[18])),
            output(event(15,27,before=True,shots=[24])),output()]
        plan=self.plan(extra_limit=0)
        first=run_match(self.s,plan,self.backend,first_clips=1)
        self.assertEqual(first['status'],'paused');self.assertEqual(self.backend.propose.call_count,1)
        p=self.s.records('pol','possession')[0]
        self.s.save('pol','possession',dict(p,notes='Human correction',start_s=11),p['revision'])
        before=self.s.records('pol','possession')
        job=run_match(self.s,plan,self.backend)
        self.assertEqual(before,self.s.records('pol','possession'))
        self.assertEqual(self.backend.propose.call_count,3)
        self.assertTrue(any('outside its possession' in x['reason'] for x in job['clips'][1]['drafts']['skipped']))
        run_match(self.s,plan,self.backend)
        self.assertEqual(self.backend.propose.call_count,3)

    def test_503_resume_skips_completed_clips(self):
        self.backend.propose.side_effect=[output(event(5,10,shots=[8])),GeminiRequestError('Mock 503',{'http_status':503,'exception_type':'ServerError'}),output(),output()]
        plan=self.plan()
        failed=run_match(self.s,plan,self.backend)
        self.assertEqual(failed['status'],'gaps');self.assertEqual(self.backend.propose.call_count,3)
        self.assertEqual([t['status'] for t in failed['clips']],['completed','failed','completed'])
        self.assertEqual(retry_preview(self.s,failed,1),[[15,35]])
        self.assertEqual(len(self.s.records('pol','shot')),1)
        self.assertEqual(get_job(self.s,plan['id'])['clips'][0]['status'],'completed')
        resumed=run_match(self.s,plan,self.backend,retry_index=1)
        self.assertEqual(resumed['status'],'completed');self.assertEqual(self.backend.propose.call_count,4)
        self.assertEqual([t['attempts'] for t in resumed['clips']],[1,2,1])
        self.assertEqual(len(self.s.records('pol','shot')),1)

    def test_timeout_change_resumes_without_replaying_success(self):
        self.backend.request_timeout_ms=120000
        plan=prepare_match(self.s,'pol','gemini-test',4,120)
        self.backend.propose.side_effect=[output(),GeminiRequestError('Mock ReadTimeout',{'exception_type':'ReadTimeout'}),output(),output(),output(),output()]
        run_match(self.s,plan,self.backend)
        changed=self.plan()
        self.assertEqual(plan['id'],changed['id'])
        self.backend.request_timeout_ms=300000
        job=run_match(self.s,changed,self.backend,retry_index=1)
        self.assertEqual(job['status'],'completed')
        self.assertEqual(self.backend.propose.call_count,6)
        self.assertEqual([t['attempts'] for t in job['clips']],[1,1,1])
        self.assertTrue(all(t['status']=='completed' for t in job['clips'][1]['retry_clips']))

    def test_targeted_extension_recovers_obscured_start(self):
        self.backend.propose.side_effect=[output(event(8,12,obscured=True)),output(),output(),output(event(6,12))]
        job=run_match(self.s,self.plan(extra_limit=1),self.backend)
        p=self.s.records('pol','possession')[0]
        self.assertEqual((p['start_s'],p['end_s']),(6,12))
        self.assertEqual(job['extra_attempts'],1);self.assertEqual(job['unresolved_boundaries'],[])
        self.assertEqual(job['extras'][0]['interval'],[0,22])

    def test_boundary_budget_includes_failed_attempt_and_stays_incomplete(self):
        self.backend.propose.side_effect=[output(event(8,12,obscured=True)),output(),output(),GeminiRequestError('Mock timeout',{'exception_type':'ReadTimeout'})]
        plan=self.plan(extra_limit=1)
        job=run_match(self.s,plan,self.backend)
        self.assertEqual(job['status'],'gaps');self.assertEqual(job['extra_attempts'],1)
        job=run_match(self.s,plan,self.backend)
        self.assertEqual(self.backend.propose.call_count,4)
        self.assertTrue(job['unresolved_boundaries'])
        self.assertFalse(self.s.records('pol','possession')[0]['complete'])

    def test_committed_clip_recovered_without_repeating_generation(self):
        plan=self.plan(extra_limit=0)
        job=run_match(self.s,plan,self.backend,first_clips=1)
        job['clips'][0]['status']='failed';checkpoint(self.s,job)
        run_match(self.s,plan,self.backend,retry_index=0)
        self.assertEqual(self.backend.propose.call_count,1)

    def test_concurrent_start_and_source_change_blocked(self):
        plan=self.plan();job=run_match(self.s,plan,self.backend,first_clips=1)
        job['status']='running';checkpoint(self.s,job)
        with self.assertRaisesRegex(ValueError,'already running'):run_match(self.s,plan,self.backend)
        self.clip.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'Source video changed'):run_match(self.s,plan,self.backend)
        self.assertEqual(self.backend.propose.call_count,1)

    def test_poland_short_retries_checkpoint_merge_and_preserve_edits(self):
        with patch('basket3x3.match_analysis.inspect_video',return_value={'duration_s':125}):
            plan=self.plan(extra_limit=0)
        timeout=GeminiRequestError('Mock 504',{'http_status':504,'exception_type':'ServerError'})
        self.backend.propose.side_effect=[*[output() for _ in range(6)],timeout,output(event(108,115,shots=[109]))]
        job=run_match(self.s,plan,self.backend)
        self.assertEqual(job['status'],'gaps')
        self.assertEqual(self.backend.propose.call_count,8)
        self.assertEqual(retry_preview(self.s,job,6),[[90,98],[96,104],[102,110]])
        adjacent=self.s.records('pol','possession')[0]
        self.s.save('pol','possession',dict(adjacent,notes='Preserve my correction'),adjacent['revision'])
        preserved=self.s.records('pol','possession')[0]
        self.backend.propose.side_effect=[output(event(93,98,after=True,shots=[97])),
            GeminiRequestError('Mock 503',{'http_status':503,'exception_type':'ServerError'}),
            output(event(108,110,after=True,shots=[109]))]
        job=run_match(self.s,plan,self.backend,retry_index=6)
        self.assertEqual(job['clips'][6]['status'],'failed')
        self.assertEqual([t['status'] for t in job['clips'][6]['retry_clips']],['completed','failed','completed'])
        self.assertEqual(retry_preview(self.s,job,6),[[96,104]])
        self.assertEqual(remaining_gaps(job)[0]['interval'],[96,104])
        # Normal Resume must not retry any failed parent or child.
        run_match(self.s,plan,self.backend)
        self.assertEqual(self.backend.propose.call_count,11)
        self.backend.propose.side_effect=[output(event(96,100,before=True,shots=[99]))]
        job=run_match(self.s,plan,self.backend,retry_index=6)
        self.assertEqual(self.backend.propose.call_count,12)
        self.assertEqual(job['clips'][6]['status'],'completed')
        self.assertEqual(remaining_gaps(job),[])
        rows=self.s.records('pol','possession')
        self.assertEqual(len(rows),2)
        self.assertEqual(next(p for p in rows if p['id']==preserved['id']),preserved)
        merged=next(p for p in rows if p['id']!=preserved['id'])
        self.assertEqual((merged['start_s'],merged['end_s']),(93,100))
        self.assertEqual(len(self.s.records('pol','shot')),3)

    def test_timeout_history_keeps_short_preview_after_later_503(self):
        import json
        self.backend.propose.side_effect=[GeminiRequestError('Mock 503',{'http_status':503}),output(),output()]
        job=run_match(self.s,self.plan(extra_limit=0),self.backend)
        self.assertEqual(retry_preview(self.s,job,0),[[0,20]])
        with self.s.db:
            for code in (504,503):
                self.s.db.execute('INSERT INTO analysis_runs(game_id,payload) VALUES (?,?)',
                    ('pol',json.dumps(dict(request_key=job['clips'][0]['request_key'],error_diagnostics={'http_status':code}))))
        self.assertEqual(retry_preview(self.s,job,0),[[0,8],[6,14],[12,20]])
        self.assertEqual(self.backend.propose.call_count,3)
        self.assertNotIn('retry_clips',get_job(self.s,job['id'])['clips'][0])

    def test_retry_buttons_preview_and_resume_only_failed_child(self):
        import os,json
        from streamlit.testing.v1 import AppTest
        with patch('basket3x3.match_analysis.inspect_video',return_value={'duration_s':125}):
            plan=self.plan(extra_limit=0)
        self.backend.propose.side_effect=[*[output() for _ in range(6)],GeminiRequestError('Mock 504',{'http_status':504}),output()]
        run_match(self.s,plan,self.backend)
        env=dict(BASKET3X3_DB=str(self.root/'db.sqlite'),GEMINI_API_KEY='fake-test-key',GEMINI_MODEL='gemini-test',GEMINI_VIDEO_FPS='4')
        with patch.dict(os.environ,env),patch('basket3x3.match_analysis.inspect_video',return_value={'duration_s':125}),patch('basket3x3.match_ui.create_backend',return_value=self.backend):
            app=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'app.py')).run(timeout=30)
            app.radio(key='workspace').set_value('Analyze').run(timeout=30)
            self.assertFalse(app.exception)
            previews=[json.loads(j.value) for j in app.json if 'request_count' in j.value]
            self.assertEqual(previews[0]['original_video_intervals_s'],[[90,98],[96,104],[102,110]])
            self.assertEqual(previews[0]['request_count'],3)
            self.assertEqual(self.backend.propose.call_count,8)
            self.backend.propose.side_effect=[output(),GeminiRequestError('Mock 503',{'http_status':503}),output()]
            next(b for b in app.button if b.label=='Run retry').click().run(timeout=30)
            self.assertFalse(app.exception)
            self.assertEqual(self.backend.propose.call_count,11)
            previews=[json.loads(j.value) for j in app.json if 'request_count' in j.value]
            self.assertEqual(previews[0]['request_count'],1)
            self.assertEqual(previews[0]['original_video_intervals_s'],[[96,104]])
            self.backend.propose.side_effect=[output()]
            next(b for b in app.button if b.label=='Resume retry').click().run(timeout=30)
            self.assertFalse(app.exception)
            self.assertEqual(self.backend.propose.call_count,12)
            self.assertFalse(any(b.label=='Run retry' or b.label=='Resume retry' for b in app.button))

    def test_progress_table_migration_backs_up_and_preserves_records(self):
        from basket3x3.store import Store
        with self.s.db:self.s.db.execute('DROP TABLE match_analysis_jobs')
        self.s.close()
        with patch('basket3x3.review.backup',side_effect=lambda s:backup(s,root=self.root/'migration-backup')) as saved:
            self.s=Store(self.root/'db.sqlite')
        saved.assert_called_once()
        self.assertEqual(self.s.game('pol'),self.game)
        self.assertEqual(self.s.db.execute('SELECT count(*) FROM match_analysis_jobs').fetchone()[0],0)

    def test_dashboard_first_three_then_resume_buttons_with_mock_backend(self):
        import os,json
        from streamlit.testing.v1 import AppTest
        game=dict(self.game,duration_s=65)
        with self.s.db:self.s.db.execute('UPDATE games SET payload=? WHERE id=?',(json.dumps(game),'pol'))
        env=dict(BASKET3X3_DB=str(self.root/'db.sqlite'),GEMINI_API_KEY='fake-test-key',GEMINI_MODEL='gemini-test',GEMINI_VIDEO_FPS='4')
        with patch.dict(os.environ,env),patch('basket3x3.match_analysis.inspect_video',return_value={'duration_s':65}),patch('basket3x3.match_ui.create_backend',return_value=self.backend):
            app=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'app.py')).run(timeout=30)
            app.radio(key='workspace').set_value('Analyze').run(timeout=30)
            self.assertFalse(app.exception)
            next(w for w in app.selectbox if w.label=='HTTP timeout (seconds)').select(300).run()
            self.backend.propose.assert_not_called()
            self.assertTrue(any(e.label=='Advanced · manual clip analysis' for e in app.expander))
            next(b for b in app.button if b.label=='Test first 3 clips').click().run(timeout=30)
            self.assertFalse(app.exception)
            self.assertEqual(self.backend.propose.call_count,3)
            next(b for b in app.button if b.label=='Resume analysis').click().run(timeout=30)
            self.assertFalse(app.exception)
            self.assertEqual(self.backend.propose.call_count,4)
            self.assertTrue(next(b for b in app.button if b.label=='Analyze match').disabled)

    def test_dashboard_restores_checkpoint_settings_instead_of_environment_defaults(self):
        import os
        from streamlit.testing.v1 import AppTest
        run_match(self.s,self.plan(),self.backend,first_clips=1)
        calls=self.backend.propose.call_count
        env=dict(BASKET3X3_DB=str(self.root/'db.sqlite'),GEMINI_API_KEY='fake-test-key',GEMINI_MODEL='gemini-test',GEMINI_VIDEO_FPS='8')
        with patch.dict(os.environ,env):
            app=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'app.py')).run(timeout=30)
            app.radio(key='workspace').set_value('Analyze').run(timeout=30)
            self.assertFalse(app.exception)
            fps=next(w for w in app.number_input if w.label=='Video sampling (fps)')
            timeout=next(w for w in app.selectbox if w.label=='HTTP timeout (seconds)')
            self.assertEqual(fps.value,4)
            self.assertEqual(timeout.value,300)
            fps.set_value(8).run()
            next(w for w in app.selectbox if w.label=='HTTP timeout (seconds)').select(120).run()
            next(b for b in app.button if b.label=='Restore saved analysis settings').click().run()
            self.assertFalse(app.exception)
            self.assertEqual(next(w for w in app.number_input if w.label=='Video sampling (fps)').value,4)
            self.assertEqual(next(w for w in app.selectbox if w.label=='HTTP timeout (seconds)').value,300)
            self.assertTrue(any(b.label=='Resume analysis' for b in app.button))
            self.assertEqual(self.backend.propose.call_count,calls)

    def test_switch_model_keeps_job_completed_records_and_one_clip_limit(self):
        import copy
        self.backend.propose.return_value=output(event(5,10,shots=[8]))
        old=self.plan(extra_limit=0)
        job=run_match(self.s,old,self.backend,first_clips=1)
        completed=copy.deepcopy(job['clips'][0])
        p=self.s.records('pol','possession')[0]
        self.s.save('pol','possession',dict(p,notes='Human correction'),p['revision'])
        preserved=self.s.records('pol','possession')[0]
        selected='gemini-3.1-flash-lite'
        fresh=prepare_match(self.s,'pol',selected,4,300,extra_limit=0)
        self.assertNotEqual(fresh['id'],old['id'])
        switched=prepare_match(self.s,'pol',selected,4,300,extra_limit=0,resume_job_id=old['id'])
        self.backend.model=selected;self.backend.version='mock-lite'
        self.backend.propose.return_value=output(event(22,30,shots=[28]))
        job=run_match(self.s,switched,self.backend,test_index=1)
        self.assertEqual(self.backend.propose.call_count,2)
        self.assertEqual(job['id'],old['id'])
        self.assertEqual(job['clips'][0],completed)
        self.assertEqual(job['clips'][1]['requested_model'],selected)
        self.assertEqual(job['clips'][1]['backend_version'],'mock-lite')
        self.assertEqual(job['clips'][2]['status'],'pending')
        self.assertEqual(next(r for r in self.s.records('pol','possession') if r['id']==preserved['id']),preserved)
        self.assertEqual(self.s.db.execute('SELECT count(*) FROM match_analysis_jobs').fetchone()[0],1)
        self.assertEqual(self.s.audit_rows('analysis_runs','pol')[-1]['requested_model'],selected)

    def test_new_model_quota_pauses_without_sending_later_clips(self):
        old=self.plan(extra_limit=0);run_match(self.s,old,self.backend,first_clips=1)
        selected='gemini-3.1-flash-lite'
        switched=prepare_match(self.s,'pol',selected,4,300,extra_limit=0,resume_job_id=old['id'])
        self.backend.model=selected
        self.backend.propose.side_effect=GeminiRequestError('Mock quota',{'http_status':429})
        job=run_match(self.s,switched,self.backend)
        self.assertEqual(job['status'],'quota_paused')
        self.assertEqual(self.backend.propose.call_count,2)
        self.assertEqual(job['clips'][2]['status'],'pending')
        self.assertEqual(job['clips'][1]['requested_model'],selected)

    def test_single_failed_clip_can_be_tested_with_new_model(self):
        old=self.plan(extra_limit=0)
        self.backend.propose.side_effect=[GeminiRequestError('Mock 503',{'http_status':503}),output(),output()]
        run_match(self.s,old,self.backend)
        selected='gemini-3.1-flash-lite'
        switched=prepare_match(self.s,'pol',selected,4,300,extra_limit=0,resume_job_id=old['id'])
        self.backend.model=selected;self.backend.propose.side_effect=[output(event(5,10,shots=[8]))]
        job=run_match(self.s,switched,self.backend,test_index=0)
        self.assertEqual(self.backend.propose.call_count,4)
        self.assertEqual(job['clips'][0]['status'],'completed')
        self.assertEqual(job['clips'][0]['requested_model'],selected)
        self.assertEqual(job['clips'][1]['requested_model'],'gemini-test')

    def test_ui_model_switch_and_single_unfinished_clip(self):
        import os
        from streamlit.testing.v1 import AppTest
        old=self.plan(extra_limit=0);run_match(self.s,old,self.backend,first_clips=1)
        env=dict(BASKET3X3_DB=str(self.root/'db.sqlite'),GEMINI_API_KEY='fake-test-key',GEMINI_MODEL='gemini-test',GEMINI_VIDEO_FPS='4')
        with patch.dict(os.environ,env),patch('basket3x3.match_ui.create_backend',return_value=self.backend) as factory:
            app=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'app.py')).run(timeout=30)
            app.radio(key='workspace').set_value('Analyze').run(timeout=30)
            next(w for w in app.selectbox if w.label=='Model for unfinished clips').select('gemini-3.1-flash-lite').run()
            self.assertFalse(app.exception);factory.assert_not_called()
            self.backend.model='gemini-3.1-flash-lite'
            next(b for b in app.button if b.label=='Test selected clip').click().run(timeout=30)
            self.assertFalse(app.exception)
            self.assertEqual(factory.call_args.kwargs['model'],'gemini-3.1-flash-lite')
            self.assertEqual(self.backend.propose.call_count,2)
            job=get_job(self.s,old['id'])
            self.assertEqual(job['clips'][0]['requested_model'],'gemini-test')
            self.assertEqual(job['clips'][1]['requested_model'],'gemini-3.1-flash-lite')
            self.assertEqual(job['clips'][2]['status'],'pending')

    def test_timestamp_conversion_keeps_obscured_flags(self):
        raw=output(event(1,8,obscured=True,shots=[6]))
        converted=convert_response(raw,'initial',15,20)
        self.assertEqual(converted['possessions'][0]['start_s'],16)
        self.assertEqual(converted['possessions'][0]['shots'][0]['video_s'],21)
        self.assertTrue(converted['possessions'][0]['start_obscured'])
        self.assertEqual(converted['possessions'][0]['fields'][0]['evidence_start_s'],16)
