import unittest
from basket3x3.plays import awarded,eligible,scoring,quick_values
from basket3x3.shot_context import intervals
from basket3x3.evaluation import passage_metrics


class PlayTests(unittest.TestCase):
    p=dict(id='p',complete=True,points=None)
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

    def test_outcome_context_crosses_initial_window(self):
        shot=dict(video_s=19.5,release_interval=[19,20])
        self.assertEqual(intervals(shot,40,3,60),[[16,26],[16,32],[16,38]])
        self.assertEqual(intervals(shot,24,3,60),[[16,24]])
        self.assertEqual(quick_values({'value':2},'Miss')['value'],2)

    def test_frozen_passages_include_undetected_events(self):
        p=dict(reference_attempts=[dict(points=1,matches=[])],predictions=[])
        self.assertEqual(passage_metrics([p])['missed'],1)

    def test_poland_repair_twice_and_keep_attempt_ids(self):
        import tempfile
        from pathlib import Path
        from basket3x3.store import Store
        from basket3x3.plays import repair_poland,export_rows
        from basket3x3.initial import skeleton
        gid='MGL_VS_POL_WOMEN_2025_SEMIFINAL'
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/'test.sqlite')
            store.add_game(dict(id=gid,title='Fixture',team='Mongolia',opponent='Poland',roster=[],roster_pending=True,duration_s=300,video_path='fixture.mp4'))
            for pid,a,b,attempts in [
                ('ai_p_a8b4ba098fe6ca356a4a',191.5,195,[('ai_s_056c36efd795b8c64005',193)]),
                ('ai_p_bb9315c6bbeefbb561eb',210,213.75,[('ai_s_232fc885f2d891e436ee',211.75),('ai_s_c1be5bc2560843584ede',212.25)])]:
                store.save(gid,'possession',dict(skeleton('possession',pid,a,b),complete=False,points=2,ending='made_basket',primary_action='isolation'))
                for sid,t in attempts:store.save(gid,'shot',skeleton('shot',sid,t,parent=pid))
            self.assertEqual(len(repair_poland(store)),5)
            before=export_rows(store,gid)
            self.assertFalse(repair_poland(store))
            self.assertEqual(export_rows(store,gid),before)
            plays,shots=before
            self.assertEqual(len(shots),3)
            self.assertEqual([s['awarded_points'] for s in shots],[0,1,None])
            self.assertEqual(shots[0]['player'],'#13')
            self.assertEqual(shots[1]['player'],'unknown')
            self.assertEqual(shots[1]['play_id'],shots[2]['play_id'])
            self.assertTrue(all(p['play_points'] is None for p in plays))
            store.close()

    def test_in_flight_release_and_later_outcome_independent(self):
        import test_gemini
        from basket3x3.backends.gemini import convert_response
        raw=test_gemini.response()
        shot=raw['possessions'][0]['shots'][0]
        shot.update(video_s=None,release_interval=[7.5,8],outcome_interval=[9.5,10])
        result=convert_response(raw,'initial',120,12)['possessions'][0]['shots'][0]
        self.assertEqual(result['release_interval'],[127.5,128])
        self.assertEqual(result['outcome_interval'],[129.5,130])
        self.assertEqual(result['video_s'],127.75)
        self.assertTrue(result['release_estimated'])

    def test_new_possession_ids_and_undo_survive_earlier_insert(self):
        import tempfile
        from pathlib import Path
        from basket3x3.store import Store
        from basket3x3.initial import skeleton
        from basket3x3.plays import export_rows,commit_edits,undo_edits
        with tempfile.TemporaryDirectory() as d:
            store=Store(Path(d)/'test.sqlite')
            store.add_game(dict(id='g',title='Fixture',team='M',opponent='P',roster=[],roster_pending=True,duration_s=100,video_path='fixture'))
            store.save('g','possession',skeleton('possession','p',20,30))
            row,=export_rows(store,'g')[0]
            store.save('g','possession',skeleton('possession','earlier',5,10))
            undo=commit_edits(store,'g',[('possession',row,dict(ending='turnover'))])
            rows,_=export_rows(store,'g')
            updated=next(p for p in rows if p['id']=='p')
            self.assertEqual((updated['play_id'],updated['ending']),(row['play_id'],'turnover'))
            undo_edits(store,'g',undo)
            self.assertEqual(next(p for p in store.records('g','possession') if p['id']=='p')['ending'],'unknown')
            store.close()

    def test_wider_clip_attaches_later_outcome_without_changing_zone(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import Mock,patch
        from basket3x3.initial import skeleton
        from basket3x3.store import Store
        from basket3x3.pilot import prepare_pilot,run_pilot
        from test_gemini import field
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'fixture.mp4';path.write_bytes(b'MOCK')
            store=Store(Path(d)/'test.sqlite')
            store.add_game(dict(id='g',title='Fixture',team='M',opponent='P',roster=[],roster_pending=True,duration_s=100,video_path=str(path)))
            store.save('g','possession',skeleton('possession','p',12,20,partial=True))
            store.save('g','shot',dict(skeleton('shot','s',19.5,parent='p'),zone='outside_arc',value=2,ai_generated=True))
            with patch('basket3x3.pilot.review_clip',return_value=path),patch('basket3x3.pilot.inspect_video',return_value={'duration_s':9}):
                plan=prepare_pilot(store,'g',16.5,25.5,'mock',4,timeout_s=300)
            plan.update(target_id='p',attempt_id='s')
            backend=Mock(model='mock',version='mock',video_fps=4,request_timeout_ms=300000,max_video_seconds=60,supports_video=True,last_metadata={})
            backend.analyze.return_value=dict(suggestions=[dict(field('result','missed',20.5,21.1),kind='shot',record_id='s')],context_status='resolved')
            run_pilot(store,plan,backend)
            row,=store.records('g','shot')
            self.assertEqual((row['id'],row['zone'],row['awarded_points'],row['outcome_interval']),('s','outside_arc',0,[20.5,21.1]))
            with self.assertRaises(ValueError):run_pilot(store,plan,backend)
            self.assertEqual(backend.analyze.call_count,1)
            store.close()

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
