"""Check stable shot selection and workspace navigation without production data."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from basket3x3 import deep_ui
from basket3x3.generation import connect, register, identity
from basket3x3.shot_chart_ui import REFERENCE


class WorkspaceTest(unittest.TestCase):
    def test_workspace_shot_sync(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            path=root/'db.sqlite'
            db=connect(path)
            game=dict(id='test',title='Test fixture',team='M',opponent='P',video_path='missing')
            register(db,game)
            cfg=dict(interval=[0,1801.72],registration=game,stream=dict(duration=1801.72),
                     source_sha256=json.loads(REFERENCE.read_text())['source_sha256'])
            with db:
                db.execute("INSERT INTO runs(id,match_id,config,status) VALUES('test','test',?,'partial')",
                           (json.dumps(cfg),))
            db.close()
            folder=root/identity('test')/'fixture'
            folder.mkdir(parents=True)
            shot=dict(id='film-52700',anchor=526.7,points=2,original_type='pull_up',original_zone='outside')
            job=dict(run='test',game=game,tracking=False,shots=[shot],model='fixture')
            (folder/'plan.json').write_text(json.dumps(job))
            with patch.dict(os.environ,BASKET3X3_AUTONOMOUS_DB=str(path)),patch.object(deep_ui,'ROOT',root):
                app=AppTest.from_file(str(Path(__file__).parents[1]/'app.py'),default_timeout=30).run()
                for page in ('Results','Dataset','Analytics'):
                    app.sidebar.radio[0].set_value(page).run()
                    self.assertFalse(app.exception)
                next(w for w in app.radio if w.label=='Analytics section').set_value('Shooting').run()
                next(w for w in app.selectbox if w.label=='Шидэлтийн нотолгоо').select('film-52700').run()
                self.assertFalse(app.exception)
                self.assertTrue(any('526.70' in w.value for w in app.subheader))
                next(w for w in app.selectbox if w.label=='Шидэлтийн нотолгоо').select('film-08775').run()
                self.assertFalse(app.exception)
                self.assertFalse(any('526.70' in w.value for w in app.subheader))
