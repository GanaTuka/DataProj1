import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from basket3x3.generation import connect,register,bundle
from basket3x3.migrate import migrate
from basket3x3.autonomous import checkpoint,decide
from basket3x3.verification import resolve
from basket3x3.vision_provider import validate, parse_packet, flag_repeated_releases


def event(**changes):
    obj=dict(kind='release',frame=1,team='team',outcome='made',value=1,live='live',outcome_frame=2,note='Release followed by rim sequence')
    return dict(obj,**changes)


class AutonomousTests(unittest.TestCase):
    def test_identical_release_description_cannot_establish_separate_attempts(self):
        packet={'events':[event(),event(frame=2),event(note='Another shooter gathers after an offensive rebound')]}
        flag_repeated_releases(packet)
        self.assertEqual(len(packet['events']),1)
        self.assertEqual(len(packet['ambiguous_releases']),2)

    def test_truncated_packet_recovers_only_complete_valid_events(self):
        frames=[dict(frame_index=10,time_s=1),dict(frame_index=20,time_s=2)]
        raw='{"events":['+json.dumps(event())+',{"kind":"release"'
        packet=parse_packet(raw,frames,truncated=True)
        self.assertEqual([e['time_s'] for e in packet['events']],[1])
        self.assertIn('limit',packet['error'])
        with self.assertRaises(json.JSONDecodeError):
            parse_packet(raw,frames)

    def test_clean_migration_and_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);old=root/'v2';new=root/'active';s=sqlite3.connect(old)
            s.executescript('create table games(id,payload);create table history(seq,game_id,kind,id,payload);create table records(game_id,kind,id,payload);create table reference_examples(payload);')
            s.execute('insert into games values(?,?)',('g',json.dumps(dict(id='g',team='M',opponent='P',title='game',video_path='original',notes='forbidden event data'))))
            s.execute('insert into records values(?,?,?,?)',('g','shot','from-provider','{"human_edited":true}'))
            s.execute('insert into history values(?,?,?,?,?)',(1,'g','shot','from-provider','{"ai_generated":true}'))
            s.execute('insert into reference_examples values(?)',('{"forbidden_reference":true}',));s.commit();s.close()
            report=migrate(old,new,root/'archive');self.assertEqual(report['mixed'],1)
            self.assertEqual(migrate(old,new,root/'archive')['backup'],report['backup'])
            with self.assertRaises(ValueError):connect(old)
            db=connect(new)
            self.assertEqual(db.execute('select count(*) from matches').fetchone()[0],1)
            self.assertNotIn('forbidden',db.execute('select metadata from matches').fetchone()[0])
            self.assertEqual(db.execute('select count(*) from evidence').fetchone()[0],0)
            db.execute("insert into runs(id,match_id,config,status) values('r','g','{}','ready')")
            self.assertFalse(bundle(db,'r')['evidence']);db.close()

    def test_provider_frames_rules_and_replay(self):
        f=[dict(frame_index=10,time_s=1),dict(frame_index=15,time_s=1.5)]
        with self.assertRaises(ValueError):validate({'events':[event(outcome_frame=1)]},f)
        with self.assertRaises(ValueError):validate({'events':[event(kind='free_throw_release',value=2)]},f)
        p=validate({'events':[event(live='replay')]},f)
        self.assertEqual(decide(p,p,[])[0]['status'],'excluded')

    def test_valid_observation_survives_invalid_sibling(self):
        frames = [dict(time_s=19, frame_index=38), dict(time_s=23, frame_index=46)]
        result = parse_packet(json.dumps({'events': [event(), event(note='')]}), frames)
        self.assertEqual([row['outcome_s'] for row in result['events']], [23])
        self.assertIn('Event 2', result['error'])

    def test_unique_corroboration_and_conflicts(self):
        p=dict(event(),time_s=19.,outcome_s=20.);objects=[{'class':'sports ball','time_s':19.1}]
        scores=[dict(samples=[dict(video_s=t,fields={'team_score':{'value':v}}) for t,v in [(17,0),(18,0),(21,1),(22,1)]])]
        def judge(primary,review,objects=objects):
            return resolve([dict(interval=[16,24],decisions=decide(primary,review,objects))],scores,{},dict(team='M',opponent='P'))[0]
        self.assertEqual(judge([p],[p])[0]['status'],'auto_accepted')
        self.assertEqual(judge([dict(p,outcome='unknown')],[p])[0]['status'],'auto_corrected')
        self.assertEqual(judge([p],[p],[])[0]['status'],'unresolved')
        self.assertEqual(judge([p],[dict(p,team='opponent')])[0]['status'],'unresolved')
        self.assertEqual(judge([p],[dict(p,team='unknown')])[0]['status'],'unresolved')
        self.assertTrue(all(d['status']=='unresolved' for d in judge([p,dict(p,time_s=19.3)],[p])))
        self.assertEqual(judge([],[p])[0]['reason'],'Blind reviewer alone proposed this event')

    def test_checkpoint_failure_pause_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=connect(Path(tmp)/'active')
            register(db,dict(id='g',title='t',team='M',opponent='P',video_path='original'))
            db.execute("insert into runs(id,match_id,config,status) values('r','g','{}','running')");db.commit()
            def fail():raise ValueError('invalid provider output')
            with self.assertRaises(ValueError):checkpoint(db,'r','primary','1',fail)
            checkpoint(db,'r','primary','1',lambda:{'events':[]})
            self.assertEqual(checkpoint(db,'r','primary','1',fail),{'events':[]})
            db.execute("update runs set status='paused'");db.commit()
            with self.assertRaises(InterruptedError):checkpoint(db,'r','review','1',fail)
            self.assertEqual(len(bundle(db,'r')['evidence']),1);db.close()

    def test_active_imports_are_provider_clean(self):
        root=Path(__file__).resolve().parents[1]
        for path in [root/'app.py',root/'pyproject.toml',*list((root/'basket3x3').rglob('*.py'))]:
            if path.name!='migrate.py':
                content=path.read_text().lower()
                for forbidden in ('google.genai','google-genai','gemini','data/project.sqlite','data/quarantine'):
                    self.assertNotIn(forbidden,content,path.name)

    def test_duplicate_prediction_and_camera_gap(self):
        from basket3x3.offline_events import reconstruct
        p=dict(event(),time_s=19.,outcome_s=20.)
        self.assertEqual(decide([p,p],[p],[])[1]['status'],'rejected')
        def o(i,k,t,**kw):return dict(id=i,kind=k,time_s=t,note='visible',**kw)
        r=reconstruct([o('g','gain_control',1,team='M'),o('s','release',2,attempt_id='a',team='P'),
                       o('c','cut',3),o('g2','gain_control',4,team='M')],'M','P',10)
        self.assertFalse(r['possessions'][0]['complete'])
        self.assertIsNone(r['possessions'][0]['end_s'])
        self.assertFalse(r['possessions'][0]['attempts'])
        self.assertEqual(len(r['unresolved']),2)

    def test_model_failure_is_bounded_and_checkpointed(self):
        from contextlib import ExitStack
        from basket3x3.autonomous import run_analysis
        from basket3x3.summary import summary
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            db = connect(Path(tmp)/'active')
            stack.callback(db.close)
            game = dict(id='g', title='test', team='M', opponent='P', video_path='original')
            register(db, game)
            config = dict(registration=game, interval=[0, 16], source_sha256='digest',
                          detector_sha256='weights', layout={}, model='fixture', budget=3,
                          stream={'duration':16})
            db.execute("insert into runs(id,match_id,config,status) values('r','g',?,'ready')",(json.dumps(config),))
            db.commit()
            prefix = 'basket3x3.autonomous.'
            stack.enter_context(patch(prefix+'file_hash',return_value='digest'))
            stack.enter_context(patch(prefix+'cv2.VideoCapture'))
            stack.enter_context(patch(prefix+'scan_window',return_value={'cuts':[]}))
            detector = stack.enter_context(patch('basket3x3.tracking.Detector'))
            detector.return_value.segment.return_value = {'interval':[0,4], 'objects':[]}
            stack.enter_context(patch(prefix+'model_info',return_value={'digest':'local'}))
            stack.enter_context(patch(prefix+'frames',return_value=[({'frame_index':1},None),({'frame_index':2},None)]))
            model = stack.enter_context(patch(prefix+'observe',return_value={'error':'Invalid packet'}))
            run_analysis(db,'r')
            self.assertEqual(model.call_count,10)
            run_analysis(db,'r')
            self.assertEqual(model.call_count,10)
            report = summary(db,'r')
            self.assertEqual(report['status'],'partial')
            self.assertEqual(report['accepted'],0)
            self.assertEqual(report['stages']['targeted']['checkpoints'],6)
            roles=[call.args[-1] for call in model.call_args_list]
            self.assertEqual(roles[:4],['initial observations','independent search for visible events']*2)

    def test_export_refuses_to_resplit_same_match(self):
        from basket3x3.dataset import export_yolo
        from basket3x3.video import file_hash
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            source=root/'video'
            source.write_bytes(b'split fixture')
            db=connect(root/'db')
            game=dict(id='g',title='G',team='M',opponent='P',video_path=str(source))
            register(db,game)
            cfg=dict(registration=game,source_sha256=file_hash(source))
            db.execute("insert into runs(id,match_id,config,status) values('r','g',?,'ready')",(json.dumps(cfg),))
            db.execute("insert into evidence values('r','objects','0','{}',0)")
            db.execute("insert into split_groups values('g','original-fixture')")
            db.commit()
            with self.assertRaisesRegex(ValueError,'Conflicting split group'):
                export_yolo(db,'r','renamed-fixture',root/'export')
            self.assertFalse((root/'export').exists())
            self.assertEqual(db.execute('select count(*) from split_groups').fetchone()[0],1)
            db.close()
