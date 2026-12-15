import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from basket3x3 import deep_analysis as deep
from basket3x3.deep_ui import remaining
from basket3x3.generation import connect, register
from basket3x3.shot_chart_ui import REFERENCE


class DeepAnalysisTest(unittest.TestCase):
    def test_poland_plan_without_inherited_predictions(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = connect(Path(tmp) / 'test.sqlite')
            game = dict(id='g', team='M', opponent='P', title='Pilot', video_path='original')
            register(db, game)
            cfg = dict(interval=[0, 1801.72], registration=game,
                       source_sha256=json.loads(REFERENCE.read_text())['source_sha256'])
            with db:
                db.execute("insert into runs(id,match_id,config,status) values('r','g',?,'partial')",
                           (json.dumps(cfg),))
            _, shots = deep.plan(db, 'r')
            self.assertEqual(len(set(s['id'] for s in shots)), 14)
            self.assertEqual(sum(s['points'] for s in shots), 18)
            self.assertLess(deep.coverage(shots), 140)
            self.assertTrue(all(a <= s['anchor'] < b for s in shots for a,b in [s['interval']]))
            self.assertEqual(remaining([{'calls': {}} for s in shots], deep.TASKS), (42, 14))
            self.assertEqual(db.execute('select count(*) from evidence').fetchone()[0], 0)
            db.close()

    @patch.object(deep, 'api')
    def test_reject_truncated_and_invalid(self, api):
        for reason, label, end in [('length','open',2), ('stop','open',3), ('stop','bad',2),
                                   ('stop','open',2)]:
            api.return_value = dict(message=dict(content=json.dumps(dict(label=label, first=1, last=end))),
                                    done_reason=reason)
            result = deep.classify('qwen3-vl:2b-instruct', dict(team='M', opponent='P'), 'pressure',
                                   [{'time_s': 527}, {'time_s': 527.1}], 'image')
            self.assertEqual(result['label'], 'open' if reason == 'stop' and end == 2 and label == 'open' else 'unknown')
            self.assertEqual(api.call_args.args[1]['options']['num_predict'], 128)
        self.assertEqual(result['evidence_s'], [527, 527.1])

    @patch.object(deep, 'sample', return_value=([], 'image'))
    @patch.object(deep, 'classify')
    def test_resume_and_bounded_reanalysis(self, classify, sample):
        job = dict(tasks=list(deep.TASKS), model='local', game={})
        state = dict(calls={})
        invalid = dict(label='unknown', error='length')
        classify.side_effect = [invalid, ValueError('offline'), invalid, invalid, invalid]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'shot.json'
            with self.assertRaisesRegex(ValueError, 'offline'):
                deep.analyze_shot(None, job, {}, path, state)
            state = json.loads(path.read_text())
            self.assertEqual(remaining([state], job['tasks']), (2, 1))
            deep.analyze_shot(None, job, {}, path, state)
            deep.analyze_shot(None, job, {}, path, state)
            self.assertEqual(len(state['calls']), 4)
            self.assertEqual(classify.call_count, 5)
            self.assertEqual(remaining([state], job['tasks']), (0, 0))

    @patch.object(deep, 'iter_frames')
    def test_retry_on_lower_native_fps(self, frames):
        frames.return_value = [(dict(frame_index=i, time_s=9+i/25), deep.np.zeros((36,64,3), dtype='uint8'))
                               for i in range(50)]
        panels, _ = deep.sample(None, dict(interval=[7,16], anchor=10, uncertain=False), 'pressure', True)
        times = [m['time_s'] for m in panels]
        self.assertEqual(times, sorted(set(times)))
        self.assertIn(10, times)
        self.assertGreater(times[-1], 10.9)
        self.assertLessEqual(len(times), 6)
