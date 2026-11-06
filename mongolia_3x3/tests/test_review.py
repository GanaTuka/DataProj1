import csv
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from basket3x3.store import Store
from basket3x3.review import queue,validate_bundle,read_csv,import_csvs,csv_text
from basket3x3.video import review_bounds,review_player_html


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.s=Store(self.root/'db.sqlite')
        self.game=dict(id='g',title='test',team='MGL',opponent='USA',duration_s=100,roster=['13'],video_path='/original.mp4')
        self.s.add_game(self.game)
        from basket3x3.review import backup
        self.backup_patch=patch('basket3x3.review.backup',side_effect=lambda store,files=():backup(store,files,self.root/'backups'))
        self.backup_patch.start()
        self.p=dict(id='001',start_s=5.,end_s=15.,action='unknown',ending='defensive_rebound',complete=False,points=None,status='draft',annotator='human',notes='')
        self.s.save('g','possession',self.p)
        self.sh=dict(id='0002',possession_id='001',video_s=10.,player='unknown',value=1,zone='inside_arc',shot_type='unknown',pressure='unknown',result='unknown',shot_clock_s=None,game_clock='',status='draft',annotator='human',notes='')

    def tearDown(self):self.backup_patch.stop();self.s.close();self.tmp.cleanup()
    def suggest(self,field='points',value=1):
        return self.s.add_suggestion('g','possession','001',field,value,5,15,'reviewer','Visible in continuous original video','AI')
    def decide(self,status,seq=None,field='points',rev=1):
        self.s.review_field('g','possession','001',field,status,5,15,'human','Reviewed complete clip',rev,seq)

    def test_queue_missing_shot_no_creation(self):
        flags=queue(self.s,'g')[0]['flags']
        self.assertIn('missing_shot',[f['field'] for f in flags])
        self.assertIn('points',[f['field'] for f in flags])
        self.assertEqual(self.s.records('g','shot'),[])
        self.s.save('g','shot',self.sh)
        self.assertFalse(any(f['field']=='missing_shot' for e in queue(self.s,'g') for f in e['flags']))

    def test_suggestion_separate_then_human_accept(self):
        seq=self.suggest()
        self.assertIsNone(self.s.records('g','possession')[0]['points'])
        self.assertEqual(self.s.records('g','possession')[0]['revision'],1)
        self.decide('accepted',seq)
        row=self.s.records('g','possession')[0]
        self.assertEqual(row['id'],'001');self.assertEqual(row['points'],1)
        self.assertEqual(row['status'],'draft');self.assertEqual(row['revision'],2)
        self.assertEqual(self.s.suggestions('g')[0]['status'],'accepted')
        self.assertEqual(self.s.field_reviews('g')[0]['evidence']['video_path'],'/original.mp4')

    def test_stale_acceptance_rolls_back(self):
        seq=self.suggest();row=self.s.records('g','possession')[0];row['notes']='changed'
        self.s.save('g','possession',row,1)
        with self.assertRaises(ValueError):self.decide('accepted',seq,rev=2)
        self.assertIsNone(self.s.records('g','possession')[0]['points'])
        self.assertEqual(self.s.suggestions('g')[0]['status'],'pending')

    def test_unknown_not_zero_and_not_resolved(self):
        self.decide('kept_unknown')
        self.assertIsNone(self.s.records('g','possession')[0]['points'])
        self.assertTrue(any(f['field']=='points' for e in queue(self.s,'g') for f in e['flags']))
        with self.assertRaises(ValueError):self.decide('confirmed')

    def test_bad_evidence(self):
        with self.assertRaises(ValueError):self.s.add_suggestion('g','possession','001','points',1,50,60,'x','wrong segment')
        with self.assertRaises(ValueError):self.s.add_suggestion('g','possession','001','points',1,10,10,'x','still frame')

    def test_accept_invalid_crossfield_is_atomic(self):
        self.s.save('g','shot',self.sh)
        seq=self.s.add_suggestion('g','shot','0002','zone','outside_arc',5,15,'ai','continuous')
        with self.assertRaises(ValueError):self.s.review_field('g','shot','0002','zone','accepted',5,15,'x','review',1,seq)
        self.assertEqual(self.s.records('g','shot')[0]['zone'],'inside_arc')
        self.assertEqual(self.s.suggestions('g')[0]['status'],'pending')

    def test_validation_links_duplicates_and_outcomes(self):
        made=dict(self.sh,result='made')
        issues=validate_bundle(self.game,[self.p],[made,dict(made)])
        self.assertTrue(any(i['field']=='id' for i in issues))
        self.assertTrue(any(i['field']=='outcomes' and i['level']=='error' for i in issues))
        bad=dict(self.sh,id='x',possession_id='nope',video_s=101)
        self.assertTrue(any(i['field']=='possession_id' for i in validate_bundle(self.game,[self.p],[bad])))
        self.assertTrue(any(i['field']=='record' for i in validate_bundle(self.game,[self.p],[bad])))

    def test_csv_preserves_blank_points_and_leading_zero_ids(self):
        pp=self.root/'possessions.csv';sp=self.root/'shots.csv'
        pp.write_text(csv_text([self.p],'possession'));sp.write_text(csv_text([],'shot'))
        rows=read_csv(pp,'possession')
        self.assertEqual(rows[0]['id'],'001');self.assertIsNone(rows[0]['points'])
        result=import_csvs(self.s,'g',pp,sp)
        self.assertEqual(result['imported'],0);self.assertEqual(result['unchanged'],1)
        self.assertTrue((Path(result['backup'])/'project.sqlite').is_file())

    def test_csv_conflict_no_overwrite(self):
        pp=self.root/'p.csv';sp=self.root/'s.csv'
        pp.write_text(csv_text([dict(self.p,points=0)],'possession'));sp.write_text(csv_text([],'shot'))
        result=import_csvs(self.s,'g',pp,sp)
        self.assertTrue(any(i['level']=='error' for i in result['issues']))
        self.assertIsNone(self.s.records('g','possession')[0]['points'])

    def test_clip_context_clamps(self):
        self.assertEqual(review_bounds(dict(start_s=1,end_s=99),100),(0,100))
        self.assertEqual(review_bounds(self.p,100),(2,18))
        file=self.root/'clip.mp4';file.write_bytes(b'test')
        html=review_player_html(file,2,18,50)
        self.assertIn('0.25',html);self.assertIn('d/fps',html);self.assertIn('origin=2.0',html)

    def test_draft_unknown_value_remains_blank(self):
        self.s.save('g','shot',dict(self.sh,value=None,zone='unknown'))
        self.assertIsNone(self.s.records('g','shot')[0]['value'])

    def test_csv_duplicate_rows_rejected(self):
        pp=self.root/'p.csv';sp=self.root/'s.csv'
        pp.write_text(csv_text([self.p,self.p],'possession'));sp.write_text(csv_text([],'shot'))
        result=import_csvs(self.s,'g',pp,sp)
        self.assertTrue(any(i['field']=='id' and i['level']=='error' for i in result['issues']))
        self.assertEqual(len(self.s.records('g','possession')),1)

    def test_cli_export_refuses_existing_csv(self):
        import io
        from contextlib import redirect_stderr
        from basket3x3.cli import main
        out=self.root/'export';out.mkdir();target=out/'shots.csv';target.write_text('preserve me')
        with patch('sys.argv',['basket3x3','--db',str(self.root/'db.sqlite'),'export','g','--out',str(out)]),redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):main()
        self.assertEqual(target.read_text(),'preserve me')
        self.assertFalse((out/'game.json').exists())

    def test_cli_export_contains_review_metadata_and_blank_points(self):
        import io
        from contextlib import redirect_stdout
        from basket3x3.cli import main
        self.suggest();out=self.root/'export'
        with patch('sys.argv',['basket3x3','--db',str(self.root/'db.sqlite'),'export','g','--out',str(out)]),redirect_stdout(io.StringIO()):main()
        bundle=json.loads((out/'game.json').read_text())
        self.assertEqual(len(bundle['suggestions']),1)
        self.assertIsNone(read_csv(out/'possessions.csv','possession')[0]['points'])
        self.assertTrue((out/'validation_report.json').exists())
