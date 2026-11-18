"""MOCKED inference tests only. No paid requests or real basketball predictions."""
import copy
import importlib.util
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from basket3x3.store import Store
from basket3x3.config import load_local_environment,GEMINI_BACKEND
from basket3x3.initial import parse_initial,proposals,save_proposals_locked,decide
from basket3x3.pilot import prepare_pilot,run_pilot,pilot_status
from basket3x3.backends.gemini import convert_response,readiness,create_backend,GeminiRequestError


def field(name,value,a=1.,b=9.,uncertainty=''):
    return dict(field_name=name,suggested_value=value,evidence_start_s=a,evidence_end_s=b,
                observable_evidence='MOCK ONLY: visible test motion',alternative_label=None,
                uncertainty_reason=uncertainty,needs_review=True)


def response():
    return dict(possessions=[dict(start_s=0.,end_s=12.,starts_before_clip=True,ends_after_clip=True,
        team_evidence='MOCK ONLY: selected team identification',live_status='live',observable_evidence='MOCK ONLY: continuous possession',
        fields=[field('primary_action','isolation'),field('action_sequence','MOCK original 121s individual attack'),field('dribble_move','step_back')],
        shots=[dict(video_s=8.,observable_evidence='MOCK ONLY: release at original 128s',
                    fields=[field('shot_type','pull_up'),field('dribble_move','step_back')])])],clip_observations='MOCK FIXTURE, not real game analysis')


class ProposalTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.s=Store(self.root/'db.sqlite');self.clip=self.root/'clip.mp4';self.clip.write_bytes(b'mock-video')
        self.game=dict(id='pol',title='MOCK Poland',team='Mongolia',opponent='Poland',roster=[],roster_pending=True,duration_s=200,video_path=str(self.clip))
        self.s.add_game(self.game)
        from basket3x3.review import backup
        self.backups=[patch('basket3x3.pilot.backup',side_effect=lambda s:backup(s,root=self.root/'backups')),
                      patch('basket3x3.review.backup',side_effect=lambda s:backup(s,root=self.root/'backups'))]
        for p in self.backups:p.start()
    def tearDown(self):
        for p in self.backups:p.stop()
        self.s.close();self.tmp.cleanup()
    def plan(self):
        with patch('basket3x3.pilot.review_clip',return_value=self.clip),patch('basket3x3.pilot.inspect_video',return_value=dict(duration_s=12)):
            return prepare_pilot(self.s,'pol',120,132,'gemini-test',8)
    def backend(self,data=None):
        b=Mock();b.request_timeout_ms=120000;b.model='gemini-test';b.version='gemini/test-mock';b.video_fps=8;b.supports_video=True;b.max_video_seconds=60;b.last_metadata={}
        b.propose.return_value=convert_response(data or response(),'initial',120,12)
        b.analyze.return_value={'suggestions':[]}
        return b
    def test_timestamps_stable_ids_partial_unknown_and_pending(self):
        data=convert_response(response(),'initial',120,12)
        items=parse_initial(data,self.game,120,132)
        self.assertEqual(items,parse_initial(data,self.game,120,132))
        self.assertEqual(items[0]['record']['start_s'],120)
        self.assertEqual(items[1]['record']['video_s'],128)
        self.assertFalse(items[0]['record']['complete'])
        self.assertEqual(next(f for f in items[0]['fields'] if f['field_name']=='primary_action')['suggested_value'],'unknown')
        b=self.backend();run_pilot(self.s,self.plan(),b)
        b.propose.assert_called_once();b.analyze.assert_not_called()
        self.assertEqual(self.s.records('pol','possession'),[])
        self.assertEqual(len(proposals(self.s,'pol')),2)
        self.assertTrue(all(p['status']=='pending' and p['needs_review'] for p in proposals(self.s,'pol')))
    def test_10_to_23_pilot_4fps_audit_and_sampling_change(self):
        with patch('basket3x3.pilot.review_clip',return_value=self.clip),patch('basket3x3.pilot.inspect_video',return_value=dict(duration_s=13)):
            plan=prepare_pilot(self.s,'pol',10,23,'gemini-test',4)
            alternate=prepare_pilot(self.s,'pol',10,23,'gemini-test',8)
        self.assertNotEqual(plan['request_key'],alternate['request_key'])
        backend=self.backend()
        with self.assertRaisesRegex(ValueError,'sampling changed'):run_pilot(self.s,plan,backend)
        backend.propose.assert_not_called()
        backend.video_fps=4
        backend.propose.return_value={'possessions':[],'clip_observations':'Mock empty clip'}
        audit=run_pilot(self.s,plan,backend)
        self.assertEqual(audit['effective_video_fps'],4)
        self.assertEqual(audit['media']['video_fps'],4)
        self.assertEqual(audit['executed_call_details'][0]['effective_video_fps'],4)
        self.assertEqual(audit['request_timeout_ms'],120000)
        self.assertEqual(audit['automatic_retries'],0)
        backend.propose.assert_called_once()
        media=backend.propose.call_args.args[0]['media']
        self.assertEqual((media['original_start_s'],media['original_end_s']),(10,23))

    def test_duplicate_submission_no_second_generation(self):
        b=self.backend();plan=self.plan();run_pilot(self.s,plan,b)
        with self.assertRaisesRegex(ValueError,'already submitted'):run_pilot(self.s,plan,b)
        self.assertEqual(b.propose.call_count,1)
        self.assertEqual(len(proposals(self.s,'pol')),2)
    def test_timeout_preview_mismatch_and_elapsed_success_failure(self):
        plan=self.plan();b=self.backend();b.request_timeout_ms=300000
        with self.assertRaisesRegex(ValueError,'Timeout changed'):run_pilot(self.s,plan,b)
        b.propose.assert_not_called()
        with patch('basket3x3.pilot.review_clip',return_value=self.clip),patch('basket3x3.pilot.inspect_video',return_value=dict(duration_s=12)):
            fresh=prepare_pilot(self.s,'pol',120,132,'gemini-test',timeout_s=300)
        self.assertEqual(plan['request_key'],fresh['request_key'])
        with patch('basket3x3.pilot.monotonic',side_effect=[10,11,14,15]):
            audit=run_pilot(self.s,fresh,b)
        self.assertEqual(audit['request_timeout_ms'],300000)
        self.assertEqual(audit['elapsed_s'],5)
        call=audit['executed_call_details'][0]
        self.assertEqual(call['elapsed_s'],3)
        self.assertEqual(call['request_timeout_ms'],300000)
        self.assertEqual(call['effective_video_fps'],8)
        with self.assertRaisesRegex(ValueError,'already submitted'):run_pilot(self.s,plan,self.backend())
        failed=dict(fresh,request_key='mock-failure')
        b.propose.side_effect=GeminiRequestError('Mock timeout')
        with patch('basket3x3.pilot.monotonic',side_effect=[20,21,24,25]):
            with self.assertRaisesRegex(ValueError,'Mock timeout'):run_pilot(self.s,failed,b)
        audit=self.s.audit_rows('analysis_runs','pol')[-1]
        self.assertEqual(audit['elapsed_s'],5)
        self.assertEqual(audit['executed_call_details'][0]['elapsed_s'],3)
        self.assertEqual(audit['automatic_retries'],0)

    def test_overlap_duplicate_prevention_preserves_ids(self):
        b=self.backend();run_pilot(self.s,self.plan(),b);before=proposals(self.s,'pol')
        changed=convert_response(response(),'initial',120,12);changed['possessions'][0]['end_s']=131.9
        items=parse_initial(changed,self.game,120,132)
        with self.s.db:result=save_proposals_locked(self.s,'pol',items,dict(run_id='mock',backend_version='mock',analysis_timestamp='mock'))
        self.assertEqual(result['created'],[]);self.assertEqual(len(result['duplicates']),2)
        self.assertEqual(proposals(self.s,'pol'),before)
    def test_accept_event_only_creates_unknown_draft_and_pending_fields(self):
        run_pilot(self.s,self.plan(),self.backend());ps=proposals(self.s,'pol')
        with self.assertRaisesRegex(ValueError,'parent possession'):decide(self.s,'pol',ps[1]['seq'],'create_draft','Human','Watched mock clip')
        decide(self.s,'pol',ps[0]['seq'],'create_draft','Human','Watched mock clip')
        decide(self.s,'pol',ps[1]['seq'],'create_draft','Human','Watched mock release')
        p=self.s.records('pol','possession')[0];shot=self.s.records('pol','shot')[0]
        self.assertEqual(p['primary_action'],'unknown');self.assertIsNone(p['points']);self.assertEqual(p['status'],'draft')
        self.assertEqual(shot['shot_type'],'unknown');self.assertIsNone(shot['value']);self.assertEqual(shot['possession_id'],p['id'])
        self.assertTrue(all(s['status']=='pending' for s in self.s.suggestions('pol')))
        with self.assertRaisesRegex(ValueError,'already reviewed'):decide(self.s,'pol',ps[0]['seq'],'create_draft','Human','Watched')
    def test_correction_never_overwrites_human(self):
        row=dict(id='human01',start_s=118.,end_s=134.,action='on_ball_screen',ending='made_basket',complete=True,points=1,status='verified',annotator='Human')
        self.s.save('pol','possession',row)
        before=self.s.db.execute('SELECT payload,revision FROM records').fetchall()
        b=self.backend();f=dict(field('primary_action','isolation',121,130),kind='possession',record_id='human01')
        b.analyze.return_value={'suggestions':[f]};run_pilot(self.s,self.plan(),b)
        b.analyze.assert_called_once();b.propose.assert_not_called()
        self.assertEqual(self.s.db.execute('SELECT payload,revision FROM records').fetchall(),before)
        sug=self.s.suggestions('pol')
        self.assertEqual(next(s['value'] for s in sug if s['field']=='primary_action'),'unknown')
        self.assertIs(next(s['value'] for s in sug if s['field']=='complete'),False)
    def test_invalid_response_failure_no_partial_storage(self):
        b=self.backend();b.propose.return_value['possessions'][0]['shots'][0]['video_s']=199
        with self.assertRaises(ValueError):run_pilot(self.s,self.plan(),b)
        b.propose.assert_called_once();self.assertEqual(proposals(self.s,'pol'),[])
        self.assertEqual(pilot_status(self.s,self.plan()['request_key']),'failed')
    def test_failed_pilot_keeps_sanitized_call_diagnostics(self):
        from basket3x3.backends.gemini import _error
        from google.genai.errors import ClientError
        b=self.backend()
        error=_error(ClientError(403,{'error':{'status':'PERMISSION_DENIED','message':'sensitive key and payload'}}))
        b.propose.side_effect=error
        with self.assertRaises(ValueError):run_pilot(self.s,self.plan(),b)
        audit=self.s.audit_rows('analysis_runs','pol')[-1]
        self.assertEqual(audit['executed_calls'],['propose'])
        self.assertEqual(audit['executed_call_details'][0]['status'],'failed')
        self.assertEqual(audit['error_diagnostics']['http_status'],403)
        self.assertNotIn('sensitive key',json.dumps(audit))
        self.assertEqual(proposals(self.s,'pol'),[])
        b.propose.assert_called_once()

    def test_changed_media_blocks_before_inference(self):
        plan=self.plan();self.clip.write_bytes(b'changed');b=self.backend()
        with self.assertRaises(ValueError):run_pilot(self.s,plan,b)
        b.propose.assert_not_called()
    def test_replay_not_proposed_and_ambiguity_unknown(self):
        r=response();r['possessions'][0]['live_status']='replay'
        self.assertEqual(parse_initial(convert_response(r,'initial',120,12),self.game,120,132),[])
        r=response();r['possessions'][0]['shots'][0]['fields'][0]['uncertainty_reason']='Gather obscured'
        items=parse_initial(convert_response(r,'initial',120,12),self.game,120,132)
        self.assertEqual(items[1]['fields'][0]['suggested_value'],'unknown')
    def test_bad_local_timestamps_and_duplicate_fields_rejected(self):
        r=response();r['possessions'][0]['shots'][0]['video_s']=128
        with self.assertRaisesRegex(ValueError,'clip-relative'):convert_response(r,'initial',120,12)
        r=response();r['possessions'][0]['fields'].append(copy.deepcopy(r['possessions'][0]['fields'][0]))
        with self.assertRaisesRegex(ValueError,'duplicate'):parse_initial(convert_response(r,'initial',120,12),self.game,120,132)
    def test_missing_dribble_field_retains_response_and_successful_call(self):
        raw=response()
        raw['possessions'][0]['fields']=[f for f in raw['possessions'][0]['fields'] if f['field_name']!='dribble_move']
        backend=self.backend(raw)
        with self.assertRaisesRegex(ValueError,'missing required fields: dribble_move'):
            run_pilot(self.s,self.plan(),backend)
        audit=self.s.audit_rows('analysis_runs','pol')[-1]
        self.assertEqual(audit['failure_stage'],'local_validation_or_storage')
        self.assertEqual(audit['executed_call_details'][0]['status'],'response_received')
        self.assertIn('returned_response',audit)
        self.assertEqual(proposals(self.s,'pol'),[])
        backend.propose.assert_called_once()

    def test_initial_requires_evidence_and_preserves_none(self):
        r=response();r['possessions'][0]['shots'][0]['observable_evidence']=''
        with self.assertRaises(ValueError):parse_initial(convert_response(r,'initial',120,12),self.game,120,132)
        r=response();r['possessions'][0]['fields'].append(field('points',None))
        rows=parse_initial(convert_response(r,'initial',120,12),self.game,120,132)
        self.assertIsNone(rows[0]['record']['points'])


@unittest.skipUnless(importlib.util.find_spec('google') is not None,'Optional Gemini SDK missing')
class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'test.mp4';self.path.write_bytes(b'mock-video')
        self.env=patch.dict(os.environ,{'GEMINI_API_KEY':'fake-unit-test-secret','GOOGLE_API_KEY':'','GEMINI_MODEL':'gemini-test','GEMINI_VIDEO_FPS':'8'},clear=True);self.env.start()
        self.request=dict(policy='Mock operational definitions',media=dict(type='video',path=str(self.path),original_start_s=120.,original_end_s=132.,timestamp_offset_s=120.))
    def tearDown(self):self.env.stop();self.tmp.cleanup()
    def api_response(self,text=None,finish='STOP'):
        return SimpleNamespace(text=json.dumps(response()) if text is None else text,candidates=[SimpleNamespace(finish_reason=finish)],model_version='gemini-test-resolved',usage_metadata=None)
    def test_real_sdk_request_shape_with_mocked_transport(self):
        client=Mock();client.models.generate_content.return_value=self.api_response()
        with patch('basket3x3.backends.gemini._client',return_value=client):
            backend=create_backend();result=backend.propose(self.request)
        client.models.generate_content.assert_called_once();client.close.assert_called_once()
        args=client.models.generate_content.call_args.kwargs
        self.assertEqual(args['contents'].parts[0].inline_data.data,b'mock-video')
        self.assertEqual(args['contents'].parts[0].video_metadata.fps,8)
        self.assertEqual(args['config'].candidate_count,1)
        self.assertTrue(args['config'].automatic_function_calling.disable)
        self.assertEqual(args['config'].response_mime_type,'application/json')
        self.assertIn('LOCAL 0',args['contents'].parts[1].text)
        self.assertIn('shot_type and dribble_move exactly once',args['contents'].parts[1].text)
        self.assertIn('primary_action, action_sequence, and dribble_move exactly once',args['contents'].parts[1].text)
        self.assertNotIn('fake-unit-test-secret',args['contents'].parts[1].text)
        self.assertEqual(result['possessions'][0]['shots'][0]['video_s'],128)
        self.assertEqual(backend.version,'gemini/gemini-test-resolved')
    def test_constructor_configures_single_attempt_without_network(self):
        from basket3x3.backends.gemini import _client
        with patch('google.genai.Client') as constructor:
            _client('fake-test-key')
        self.assertEqual(constructor.call_args.kwargs['http_options'].retry_options.attempts,1)
        self.assertEqual(constructor.call_args.kwargs['http_options'].timeout,120000)
    def test_deadline_error_explains_timeout_without_echoing_provider_content(self):
        from basket3x3.backends.gemini import _error
        from google.genai.errors import ServerError
        error=_error(ServerError(504,{'error':{'code':504,'status':'DEADLINE_EXCEEDED','message':'fake-unit-test-secret'}}))
        self.assertIn('exceeded the processing deadline',str(error))
        self.assertNotIn('fake-unit-test-secret',str(error))
        self.assertEqual(error.diagnostics['http_status'],504)

    def test_model_override_reaches_sdk_without_changing_environment(self):
        with patch('google.genai.Client') as constructor:
            constructor.return_value.models.generate_content.return_value=self.api_response()
            create_backend(video_fps=4,timeout_s=300,model='gemini-3.1-flash-lite').propose(self.request)
        self.assertEqual(constructor.return_value.models.generate_content.call_args.kwargs['model'],'gemini-3.1-flash-lite')
        self.assertEqual(os.environ['GEMINI_MODEL'],'gemini-test')
        self.assertEqual(constructor.call_args.kwargs['http_options'].timeout,300000)
        self.assertEqual(constructor.call_args.kwargs['http_options'].retry_options.attempts,1)

    def test_partial_draft_conversion_keeps_valid_parent_and_sibling(self):
        raw=response();p=raw['possessions'][0]
        p['shots'].append(dict(p['shots'][0],video_s=120))
        raw['possessions'].append(dict(p,start_s=None))
        out=convert_response(raw,'initial',120,12,allow_partial=True)
        self.assertEqual(len(out['possessions']),1)
        self.assertEqual([s['video_s'] for s in out['possessions'][0]['shots']],[128])
        self.assertEqual(len(out['timestamp_skips']),2)
        with self.assertRaises(GeminiRequestError) as err:
            convert_response(dict(raw,possessions=[raw['possessions'][1]]),'initial',120,12,allow_partial=True)
        self.assertEqual(err.exception.diagnostics['stage'],'draft_timestamp_validation')

    def test_invalid_timestamp_retained_and_schema_bounded(self):
        raw=response();raw['possessions'][0]['shots'][0]['video_s']=128
        client=Mock();client.models.generate_content.return_value=self.api_response(text=json.dumps(raw))
        with patch('basket3x3.backends.gemini._client',return_value=client):
            backend=create_backend()
            with self.assertRaisesRegex(GeminiRequestError,'shot.video_s: 128'):
                backend.propose(self.request)
        self.assertEqual(backend.last_metadata['raw_response'],raw)
        schema=client.models.generate_content.call_args.kwargs['config'].response_json_schema
        properties=schema['properties']['possessions']['items']['properties']
        self.assertEqual(properties['start_s']['maximum'],12)
        self.assertEqual(properties['shots']['items']['properties']['video_s']['maximum'],12)
        client.models.generate_content.assert_called_once()

    def test_selected_300_seconds_reaches_sdk_in_milliseconds(self):
        with patch('google.genai.Client') as constructor:
            constructor.return_value.models.generate_content.return_value=self.api_response()
            create_backend(video_fps=4,timeout_s=300).propose(self.request)
        options=constructor.call_args.kwargs['http_options']
        self.assertEqual(options.timeout,300000)
        self.assertEqual(options.retry_options.attempts,1)
        constructor.return_value.models.generate_content.assert_called_once()
        with self.assertRaises(ValueError):create_backend(timeout_s=0)

    def test_selected_fps_overrides_environment_in_actual_sdk_payload(self):
        for fps in (4.,8.):
            with self.subTest(fps=fps):
                client=Mock();client.models.generate_content.return_value=self.api_response()
                with patch('basket3x3.backends.gemini._client',return_value=client):
                    backend=create_backend(video_fps=fps);backend.propose(self.request)
                self.assertEqual(client.models.generate_content.call_args.kwargs['contents'].parts[0].video_metadata.fps,fps)
                self.assertEqual(backend.last_metadata['video_fps'],fps)
                client.models.generate_content.assert_called_once()
        self.assertEqual(os.environ['GEMINI_VIDEO_FPS'],'8')
        with self.assertRaises(ValueError):create_backend(video_fps=0)

    def test_no_retry_or_secret_echo_on_api_error(self):
        client=Mock();client.models.generate_content.side_effect=RuntimeError('fake-unit-test-secret sensitive URL')
        with patch('basket3x3.backends.gemini._client',return_value=client):
            with self.assertRaises(GeminiRequestError) as caught:create_backend().propose(self.request)
        self.assertNotIn('fake-unit-test-secret',str(caught.exception));self.assertEqual(client.models.generate_content.call_count,1)
    def test_provider_diagnostics_exclude_credentials_and_request(self):
        from google.genai.errors import ClientError
        client=Mock()
        client.models.generate_content.side_effect=ClientError(400,{'error':{
            'code':400,'status':'INVALID_ARGUMENT','message':'fake-unit-test-secret request video private prompt',
            'details':[{'request':'private prompt'}]}})
        with patch('basket3x3.backends.gemini._client',return_value=client):
            backend=create_backend()
            with self.assertRaises(GeminiRequestError) as caught:backend.propose(self.request)
        diagnostics=caught.exception.diagnostics
        self.assertEqual(diagnostics['exception_type'],'ClientError')
        self.assertEqual(diagnostics['http_status'],400)
        self.assertEqual(diagnostics['provider_code'],'INVALID_ARGUMENT')
        self.assertEqual(diagnostics['stage'],'generate_content')
        saved=json.dumps(backend.last_metadata)+str(caught.exception)
        for secret in ('fake-unit-test-secret','private prompt','request video'):
            self.assertNotIn(secret,saved)
        self.assertEqual(client.models.generate_content.call_count,1)

    def test_invalid_json_and_truncation_no_repair_request(self):
        for text,finish in [('{bad','STOP'),('{"possessions":[],"possessions":[]}','STOP'),('{}','MAX_TOKENS')]:
            client=Mock();client.models.generate_content.return_value=self.api_response(text,finish)
            with patch('basket3x3.backends.gemini._client',return_value=client):
                with self.assertRaises(ValueError):create_backend().propose(self.request)
            self.assertEqual(client.models.generate_content.call_count,1)
    def test_readiness_does_not_create_client_or_print_key(self):
        with patch('basket3x3.backends.gemini._client') as factory:
            state=readiness();create_backend()
        factory.assert_not_called();self.assertTrue(state['ready']);self.assertNotIn('fake-unit-test-secret',json.dumps(state))
        os.environ['GEMINI_MODEL']='replace-with-current-video-model-id'
        self.assertFalse(readiness()['ready'])
    def test_correction_timestamp_conversion(self):
        r={'suggestions':[dict(field('video_s',8.,7,9),kind='shot',record_id='shot01')]}
        converted=convert_response(r,'correction',120,12)['suggestions'][0]
        self.assertEqual(converted['suggested_value'],128);self.assertEqual(converted['evidence_start_s'],127)
    def test_dotenv_shell_precedence_and_no_expansion(self):
        path=Path(self.tmp.name)/'.env';path.write_text('GEMINI_MODEL=gemini-file\nGEMINI_API_KEY=${SHOULD_NOT_EXPAND}\nBASKET3X3_BACKEND='+GEMINI_BACKEND+'\n')
        load_local_environment(path)
        self.assertEqual(os.environ['GEMINI_MODEL'],'gemini-test')
        self.assertEqual(os.environ['GEMINI_API_KEY'],'fake-unit-test-secret')
        self.assertEqual(os.environ['BASKET3X3_BACKEND'],GEMINI_BACKEND)


if __name__=='__main__':unittest.main()
