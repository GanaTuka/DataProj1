import json
import sqlite3
import unittest
from types import SimpleNamespace

from basket3x3.film_review_ui import saved_review


class FilmReviewTests(unittest.TestCase):
    def test_match_scoped_links_and_revisions(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.execute('CREATE TABLE analysis_runs(seq INTEGER PRIMARY KEY,game_id TEXT,payload TEXT)')
        store = SimpleNamespace(db=db)
        def insert(workflow, **data):
            db.execute('INSERT INTO analysis_runs(game_id,payload) VALUES(?,?)',
                       ('pol', json.dumps(dict(workflow=workflow, **data))))
        insert('full_video_frame_review', run_id='r', scoring_events=[
            dict(scoreboard_s=50, possession_id=None, attempt_id=None, comment='Link open')])
        insert('film_attempt_context', parent_run_id='r', attempts=[
            dict(attempt_id='replay', possession_id='p', video_s=60, finding='Check footage', comment='Draft')])
        insert('film_score_links', parent_run_id='r', links=[
            dict(scoreboard_s=50, possession_id='p', attempt_id='live')])
        insert('film_score_links', parent_run_id='another', links=[
            dict(scoreboard_s=50, possession_id='wrong', attempt_id='wrong')])
        shots = [dict(id='live', possession_id='p', video_s=45, film_comment='Return pass and finish'),
                 dict(id='replay', status='excluded', exclusion_reason='Repeated shot')]
        self.assertIsNone(saved_review(store,'usa',[],[]))
        _, events, notes = saved_review(store,'pol',[dict(id='p')],shots)
        self.assertEqual((events[0]['attempt_id'],events[0]['comment']),('live','Return pass and finish'))
        self.assertEqual([(v['attempt_id'],v['finding']) for v in notes],
                         [('live','Close-up review'),('replay','Excluded')])
