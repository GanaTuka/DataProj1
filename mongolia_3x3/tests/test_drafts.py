"""Mocked draft workflow: no external inference requests."""
from unittest.mock import patch
import unittest
import test_gemini as fixtures
from test_gemini import response
from basket3x3.pilot import prepare_pilot,run_pilot
from basket3x3.initial import decide
from basket3x3.drafts import save_pending_drafts,parse_drafts,save_drafts_locked
from basket3x3.backends.gemini import convert_response


class DraftTests(unittest.TestCase):
    setUp=fixtures.ProposalTests.setUp
    tearDown=fixtures.ProposalTests.tearDown
    plan=fixtures.ProposalTests.plan
    backend=fixtures.ProposalTests.backend
    def draft_plan(self):
        with patch('basket3x3.pilot.review_clip',return_value=self.clip),patch('basket3x3.pilot.inspect_video',return_value=dict(duration_s=12)):
            return prepare_pilot(self.s,'pol',120,132,'gemini-test',save_as_drafts=True)

    def test_direct_analysis_drafts_and_manual_corrections_survive_rerun(self):
        backend=self.backend();audit=run_pilot(self.s,self.draft_plan(),backend)
        self.assertEqual(audit['drafts']['possessions_saved'],1)
        self.assertEqual(audit['drafts']['shots_saved'],1)
        shot=self.s.records('pol','shot')[0]
        self.assertEqual(shot['shot_type'],'pull_up')
        self.assertEqual(shot['status'],'draft')
        self.assertTrue(shot['ai_generated']);self.assertTrue(shot['ai_comment'])
        self.s.save('pol','shot',dict(shot,shot_type='layup',notes='Human correction'),shot['revision'])
        before=self.s.records('pol','shot')
        rerun=run_pilot(self.s,self.draft_plan(),self.backend())
        self.assertEqual(rerun['drafts']['shots_saved'],0)
        self.assertEqual(before,self.s.records('pol','shot'))
        self.assertIn('returned_response',audit)

    def test_existing_parent_reused_pending_shot_attached(self):
        run_pilot(self.s,self.plan(),self.backend())
        from basket3x3.initial import proposals
        parent=proposals(self.s,'pol')[0]
        decide(self.s,'pol',parent['seq'],'create_draft','Human','Original saved boundary')
        row=self.s.records('pol','possession')[0]
        self.s.save('pol','possession',dict(row,start_s=121,end_s=131,notes='Keep my edits'),row['revision'])
        before=self.s.records('pol','possession')
        report=save_pending_drafts(self.s,'pol')
        self.assertEqual(report['possessions_saved'],0);self.assertEqual(report['shots_saved'],1)
        self.assertEqual(before,self.s.records('pol','possession'))
        self.assertEqual(self.s.records('pol','shot')[0]['possession_id'],row['id'])
        self.assertEqual(save_pending_drafts(self.s,'pol')['shots_saved'],0)

    def test_model_cannot_waive_review_or_discard_valid_draft(self):
        raw=convert_response(response(),'initial',120,12)
        raw['possessions'][0]['fields'][0]['needs_review']=False
        rows,skipped=parse_drafts(raw,self.game,120,132)
        self.assertFalse(skipped)
        self.assertTrue(rows[0]['fields'][0]['needs_review'])
        self.assertIs(raw['possessions'][0]['fields'][0]['needs_review'],False)

    def test_invalid_field_evidence_keeps_valid_event_without_label(self):
        raw=response()
        for f in raw['possessions'][0]['shots'][0]['fields']:
            f['evidence_end_s']=f['evidence_start_s']
        data=convert_response(raw,'initial',120,12,allow_partial=True)
        rows,skipped=parse_drafts(data,self.game,120,132)
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[1]['record']['shot_type'],'unknown')
        self.assertFalse(rows[1]['fields'])
        self.assertTrue(data['timestamp_skips'])
    def test_invalid_shot_skipped_valid_possession_saved(self):
        raw=convert_response(response(),'initial',120,12)
        raw['possessions'][0]['shots'][0]['video_s']=150
        rows,skipped=parse_drafts(raw,self.game,120,132)
        self.assertEqual(len(rows),1);self.assertEqual(len(skipped),1)
        with self.s.db:report=save_drafts_locked(self.s,'pol',rows,{})
        self.assertEqual(report['possessions_saved'],1)

    def test_team_guard_and_uncertain_live_skipped(self):
        raw=convert_response(response(),'initial',120,12)
        raw['possessions'][0]['live_status']='unknown'
        rows,skipped=parse_drafts(raw,self.game,120,132)
        self.assertFalse(rows);self.assertTrue(skipped)
        raw['possessions'][0]['live_status']='live'
        rows,_=parse_drafts(raw,self.game,120,132)
        rows[0]['record']['team']='Poland'
        with self.s.db:report=save_drafts_locked(self.s,'pol',rows,{})
        self.assertEqual(report['possessions_saved'],0);self.assertEqual(report['shots_saved'],0)

    def test_deleted_shot_not_recreated_and_linked_parent_protected(self):
        run_pilot(self.s,self.draft_plan(),self.backend())
        p=self.s.records('pol','possession')[0];s=self.s.records('pol','shot')[0]
        with self.assertRaisesRegex(ValueError,'relink'):self.s.delete_draft('pol','possession',p['id'],p['revision'])
        self.s.delete_draft('pol','shot',s['id'],s['revision'])
        rows,_=parse_drafts(convert_response(response(),'initial',120,12),self.game,120,132)
        with self.s.db:report=save_drafts_locked(self.s,'pol',rows,{})
        self.assertEqual(report['shots_saved'],0)
        self.assertEqual(report['skipped'][0]['reason'],'Previously deleted by user')
