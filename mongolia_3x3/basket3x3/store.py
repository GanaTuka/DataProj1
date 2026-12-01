"""SQLite persistence, atomic revisions, and an append-only change history."""
import json
import sqlite3
from pathlib import Path
from .schema import validate_game, validate_record


class Store:
    def __init__(self, path="data/project.sqlite"):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        tables={r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'records' in tables and ('match_analysis_jobs' not in tables or 'label_categories' not in tables or 'scene_windows_v1' not in tables):
            from .review import backup
            dest = backup(self)
            with sqlite3.connect(dest / 'project.sqlite') as copy:
                if copy.execute('PRAGMA integrity_check').fetchone() != ('ok',):
                    raise ValueError('Backup failed integrity check')
        self.db.executescript('''
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS scene_windows_v1(
          job TEXT, idx INTEGER, game_id TEXT REFERENCES games(id), config TEXT, start_s REAL,
          end_s REAL, status TEXT, payload TEXT, elapsed_s REAL, planned INTEGER, PRIMARY KEY(job,idx));
        CREATE TABLE IF NOT EXISTS label_categories(field TEXT,label TEXT,description TEXT,enabled INTEGER,PRIMARY KEY(field,label));
        CREATE TABLE IF NOT EXISTS review_sources(
          seq INTEGER PRIMARY KEY, game_id TEXT, kind TEXT, path TEXT, sha256 TEXT, backup TEXT,
          created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS field_reviews(
          seq INTEGER PRIMARY KEY, game_id TEXT, kind TEXT, id TEXT, field TEXT,
          payload TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS suggestions(
          seq INTEGER PRIMARY KEY, game_id TEXT, kind TEXT, id TEXT, field TEXT,
          payload TEXT, status TEXT DEFAULT 'pending', created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS analysis_runs(
          seq INTEGER PRIMARY KEY, game_id TEXT, payload TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS reference_examples(
          seq INTEGER PRIMARY KEY, game_id TEXT, kind TEXT, id TEXT, field TEXT,
          payload TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS suggestion_events(
          seq INTEGER PRIMARY KEY, suggestion_seq INTEGER, payload TEXT,
          created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS initial_proposals(
          seq INTEGER PRIMARY KEY, game_id TEXT, kind TEXT, id TEXT, payload TEXT,
          status TEXT DEFAULT 'pending', created_at TEXT DEFAULT CURRENT_TIMESTAMP,
          UNIQUE(game_id,kind,id));
        CREATE TABLE IF NOT EXISTS initial_proposal_events(
          seq INTEGER PRIMARY KEY, proposal_seq INTEGER, payload TEXT,
          created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS match_analysis_jobs(
          id TEXT PRIMARY KEY, game_id TEXT, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS pilot_requests(
          request_key TEXT PRIMARY KEY, game_id TEXT, run_id TEXT, status TEXT,
          created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS games(id TEXT PRIMARY KEY, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS records(
          game_id TEXT REFERENCES games(id), kind TEXT, id TEXT, payload TEXT NOT NULL,
          revision INTEGER NOT NULL, PRIMARY KEY(game_id,kind,id));
        CREATE TABLE IF NOT EXISTS history(
          seq INTEGER PRIMARY KEY, game_id TEXT, kind TEXT, id TEXT,
          revision INTEGER, payload TEXT, changed_at TEXT DEFAULT CURRENT_TIMESTAMP);
        ''')

    def close(self):
        self.db.close()

    def add_game(self, game):
        validate_game(game)
        try:
            with self.db:
                self.db.execute("INSERT INTO games VALUES (?,?)", (game["id"], json.dumps(game)))
        except sqlite3.IntegrityError as exc:
            raise ValueError("Game ID already exists; choose a unique ID") from exc

    def set_kit_colors(self, gid, colors):
        from .jerseys import COLORS
        if set(colors)!={'team','opponent'} or any(c is not None and c not in COLORS for c in colors.values()):
            raise ValueError("Unsupported kit colors")
        with self.db:
            self.db.execute("UPDATE games SET payload=json_set(payload,'$.kit_colors',json(?)) WHERE id=?",
                            (json.dumps(colors),gid))

    def games(self):
        return [json.loads(r[0]) for r in self.db.execute("SELECT payload FROM games ORDER BY id")]

    def game(self, game_id):
        r = self.db.execute("SELECT payload FROM games WHERE id=?", (game_id,)).fetchone()
        if not r:
            raise ValueError("Unknown game ID")
        return json.loads(r[0])

    def records(self, game_id, kind):
        rows=[dict(json.loads(p), revision=v) for p, v in self.db.execute(
            "SELECT payload,revision FROM records WHERE game_id=? AND kind=? ORDER BY id", (game_id, kind))]

        if kind=='possession':
            from .schema import canonical_possession
            return [canonical_possession(r) for r in rows]
        return rows

    def save(self, game_id, kind, row, expected_revision=0):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return self._save_locked(game_id, kind, row, expected_revision)

    def _save_locked(self, game_id, kind, row, expected_revision=0, *, final_records=None):
        row = {k: v for k, v in row.items() if k != "revision"}
        game = self.game(game_id)
        if kind == "possession":
            from .schema import canonical_possession
            row=canonical_possession(row)
        if kind=="shot":
            from .plays import awarded
            row["awarded_points"]=awarded(row)
        validate_record(kind, row, game)
        prior = self.db.execute("SELECT revision FROM records WHERE game_id=? AND kind=? AND id=?",
                                (game_id, kind, row["id"])).fetchone()
        revision = prior[0] if prior else 0
        if revision != expected_revision:
            raise ValueError("Record changed or ID exists. Reload before saving.")
        if kind == "shot":
            parents = final_records["possession"] if final_records is not None else {p["id"]: p for p in self.records(game_id, "possession")}
            p = parents.get(row["possession_id"])
            if not p:
                raise ValueError("Create the linked possession first")
            if not p["start_s"] <= row["video_s"] <= p["end_s"]:
                raise ValueError("Shot time is outside its possession")
        else:
            shots = final_records["shot"].values() if final_records is not None else self.records(game_id,"shot")
            for s in shots:
                if s["possession_id"] == row["id"] and not row["start_s"] <= s["video_s"] <= row["end_s"]:
                    raise ValueError("New possession times exclude a linked shot; correct the shot first")
        encoded = json.dumps(row, ensure_ascii=False, allow_nan=False)
        self.db.execute("INSERT OR REPLACE INTO records VALUES (?,?,?,?,?)",
                        (game_id, kind, row["id"], encoded, revision + 1))
        self.db.execute("INSERT INTO history(game_id,kind,id,revision,payload) VALUES (?,?,?,?,?)",
                        (game_id, kind, row["id"], revision + 1, encoded))
        return revision + 1

    def delete_draft(self,game_id,kind,rid,expected_revision):
        from .review import backup
        backup(self)
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            self._delete_draft_locked(game_id,kind,rid,expected_revision)

    def _delete_draft_locked(self,game_id,kind,rid,expected_revision):
        row=next((r for r in self.records(game_id,kind) if r['id']==rid),None)
        if not row or row['revision']!=expected_revision or row['status']!='draft':
            raise ValueError('Only an unchanged draft can be deleted')
        if kind=='possession' and any(s['possession_id']==rid for s in self.records(game_id,'shot')):
            raise ValueError('Delete or relink its shots before deleting this possession')
        self.db.execute('INSERT INTO history(game_id,kind,id,revision,payload) VALUES (?,?,?,?,?)',
            (game_id,kind,rid,expected_revision+1,json.dumps(dict(row,_deleted=True,_kind=kind))))
        self.db.execute('DELETE FROM records WHERE game_id=? AND kind=? AND id=?',(game_id,kind,rid))

    def field_reviews(self, game_id):
        latest = {}
        for kind, rid, field, payload in self.db.execute(
                "SELECT kind,id,field,payload FROM field_reviews WHERE game_id=? ORDER BY seq", (game_id,)):
            item=dict(json.loads(payload), kind=kind, id=rid, field=field)
            prior=latest.get((kind,rid,field))
            # Rejection audits a proposal, without undoing an unchanged human decision.
            if item['status']=='rejected' and prior and prior['label']==item['label'] and prior['status'] in ('confirmed','human_accepted','human_edited'):continue
            latest[(kind,rid,field)] = item
        return list(latest.values())

    def suggestions(self, game_id):
        return [dict(json.loads(payload), seq=seq, kind=kind, id=rid, field=field, status=status)
                for seq, kind, rid, field, payload, status in self.db.execute(
                    "SELECT seq,kind,id,field,payload,status FROM suggestions WHERE game_id=? ORDER BY seq", (game_id,))]

    def _evidence(self, game_id, kind, rid, field, start_s, end_s, reviewer, note):
        from .review import FIELDS
        from .schema import number, text
        if kind not in FIELDS or field not in (*FIELDS[kind], 'action'):
            raise ValueError("Unsupported review field")
        row = next((r for r in self.records(game_id, kind) if r['id'] == rid), None)
        if not row: raise ValueError("Unknown annotation ID")
        text(reviewer, "Reviewer"); text(note, "Evidence note")
        game = self.game(game_id)
        if not game.get('video_path'): raise ValueError("Register the original video first")
        number(start_s, "Evidence start", 0, game['duration_s'])
        number(end_s, "Evidence end", start_s, game['duration_s'])
        if end_s <= start_s: raise ValueError("Evidence interval must have duration")
        parent = row if kind == 'possession' else next(p for p in self.records(game_id, 'possession') if p['id'] == row['possession_id'])
        if field not in ('start_s','end_s') and not (kind=='shot' and field=='result' and start_s<=row['video_s']+30 and end_s>=row['video_s']) and (end_s <= parent['start_s'] or start_s >= parent['end_s']):
            raise ValueError("Evidence must overlap this possession")
        return row, dict(start_s=start_s, end_s=end_s, video_path=game['video_path'],
                         reviewer=reviewer, note=note, method='continuous_video_review')

    def add_suggestion(self, game_id, kind, rid, field, value, start_s, end_s, reviewer, note, source='reviewer', metadata=None, _commit=True):
        if source not in ('AI', 'reviewer'): raise ValueError("Unknown suggestion source")
        row, evidence = self._evidence(game_id, kind, rid, field, start_s, end_s, reviewer, note)
        # Validate proposed type and category without writing confirmed labels. Cross-field
        # constraints (e.g. zone + value) are validated again on human acceptance.
        from .review import FIELDS
        from .schema import ACTIONS, DRIBBLE_MOVES, ENDINGS, ZONES, SHOT_TYPES, PRESSURES, RESULTS, number, primary_action
        choices = dict(action=ACTIONS, primary_action=ACTIONS, dribble_move=DRIBBLE_MOVES, live_status=("unknown","live","replay","interrupted"), ending=ENDINGS, zone=ZONES, shot_type=SHOT_TYPES,
                       pressure=PRESSURES, result=RESULTS, player=[*self.game(game_id)['roster'], 'unknown'])
        if field in choices and value not in choices[field]: raise ValueError("Invalid suggested label")
        if field == 'complete' and value is not None and type(value) is not bool: raise ValueError("Expected boolean")
        if field in ('start_s','end_s','video_s') and value is not None: number(value,field,0,self.game(game_id)['duration_s'])
        if field in ('points','score_before','score_after') and value is not None:
            number(value,field)
            if int(value)!=value: raise ValueError("Points must be whole numbers")
        if field == 'value' and (value not in (None,1,2) or isinstance(value,bool)): raise ValueError("Shot value must be 1, 2 or blank")
        if field == 'shot_clock_s' and value is not None:number(value,field,0,12)
        if field == 'game_clock' and value:
            from .review import valid_clock
            if not valid_clock(value): raise ValueError("Invalid game clock")
        if field == 'possession_id' and value not in [p['id'] for p in self.records(game_id,'possession')]:
            raise ValueError("Unknown possession link")
        if field in ('action_sequence','replay_of') and not isinstance(value,str):raise ValueError('Expected text')
        metadata = dict(metadata or {})
        baseline = primary_action(row) if field=='primary_action' else row.get(field)
        evidence['method'] = metadata.get('evidence_method', 'external_AI_suggestion' if source=='AI' else 'continuous_video_review')
        payload = dict(metadata, value=value, baseline=baseline, revision=row['revision'], evidence=evidence, source=source,
                       record_id=rid, field_name=field, original_value=baseline, suggested_value=value,
                       evidence_start_s=start_s, evidence_end_s=end_s, observable_evidence=note,
                       needs_review=True)
        payload.setdefault('alternative_label',None)
        payload.setdefault('uncertainty_reason','')
        payload.setdefault('backend_version','manual / not executed here')
        from datetime import datetime, timezone
        payload.setdefault('analysis_timestamp',datetime.now(timezone.utc).isoformat())
        cur=self.db.execute("INSERT INTO suggestions(game_id,kind,id,field,payload) VALUES(?,?,?,?,?)",
                            (game_id,kind,rid,field,json.dumps(payload,ensure_ascii=False,allow_nan=False)))
        if _commit:self.db.commit()
        return cur.lastrowid

    def review_field(self, game_id, kind, rid, field, status, start_s, end_s, reviewer, note, expected_revision, suggestion_seq=None, edited_value=None):
        from .schema import primary_action
        from .review import blank, ENUMS
        if status not in ('confirmed','kept_unknown','rejected','accepted','edited'): raise ValueError("Invalid review decision")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row, evidence=self._evidence(game_id,kind,rid,field,start_s,end_s,reviewer,note)
            value=primary_action(row) if field=='primary_action' else row.get(field)
            if row['revision']!=expected_revision:raise ValueError("Annotation changed; reload before reviewing")
            proposal=None
            if suggestion_seq is not None:
                proposal=next((p for p in self.suggestions(game_id) if p['seq']==suggestion_seq and p['kind']==kind and p['id']==rid and p['field']==field),None)
                if not proposal or proposal['status']!='pending':raise ValueError("Suggestion is no longer pending")
            if status in ('accepted','rejected') and proposal is None:raise ValueError("Choose a pending suggestion")
            revision=row['revision']
            if status=='accepted':
                if proposal['revision']!=row['revision'] or proposal['baseline']!=value:
                    raise ValueError("Stale suggestion: annotation changed; rerun or edit after review")
                value=proposal['value']
            elif status=='edited':value=edited_value
            elif status=='kept_unknown':
                if field in ('start_s','end_s','video_s','possession_id'):
                    raise ValueError('Structural times/links cannot be blank; correct boundaries in the editor')
                value='unknown' if field in ENUMS else ('' if field in ('game_clock','action_sequence','replay_of') else None)
            elif status=='confirmed' and (blank(value) or (field=='complete' and value is not True)):
                raise ValueError("Use Keep unknown for unresolved/incomplete labels")
            if status in ('accepted','edited','kept_unknown') and value != (primary_action(row) if field=='primary_action' else row.get(field)):
                row[field]=value
                row['status']='draft'
                revision=self._save_locked(game_id,kind,row,expected_revision)
            if proposal:
                self.db.execute("UPDATE suggestions SET status=? WHERE seq=?",(status,suggestion_seq))
                self.db.execute("INSERT INTO suggestion_events(suggestion_seq,payload) VALUES (?,?)",
                    (suggestion_seq,json.dumps(dict(decision=status,reviewer=reviewer,evidence=evidence),ensure_ascii=False)))
            payload=dict(status={'accepted':'human_accepted','edited':'human_edited'}.get(status,status),
                label=value, revision=revision,evidence=evidence,suggestion_seq=suggestion_seq)
            self.db.execute("INSERT INTO field_reviews(game_id,kind,id,field,payload) VALUES(?,?,?,?,?)",
                (game_id,kind,rid,field,json.dumps(payload,ensure_ascii=False,allow_nan=False)))

    def audit_rows(self, table, game_id):
        if table not in ('analysis_runs','reference_examples'):raise ValueError('Unsupported audit table')
        return [dict(json.loads(payload),seq=seq,created_at=created) for seq,payload,created in self.db.execute(
            f'SELECT seq,payload,created_at FROM {table} WHERE game_id=? ORDER BY seq',(game_id,))]

    def export(self, game_id):
        from .initial import proposals
        from .plays import export_rows
        possessions,shots=export_rows(self,game_id)
        from .scenes import stored_windows
        return dict(camera_windows=stored_windows(self,game_id),match_analysis_jobs=[json.loads(r[0]) for r in self.db.execute('SELECT payload FROM match_analysis_jobs WHERE game_id=?',(game_id,))],
                    initial_proposals=proposals(self,game_id),
                    initial_proposal_history=[dict(seq=seq,proposal_seq=pid,**json.loads(p)) for seq,pid,p in self.db.execute(
                        'SELECT e.seq,e.proposal_seq,e.payload FROM initial_proposal_events e JOIN initial_proposals p ON p.seq=e.proposal_seq WHERE p.game_id=? ORDER BY e.seq',(game_id,))],
                    game=self.game(game_id), shots=shots,
                    possessions=possessions,
                    field_reviews=self.field_reviews(game_id), suggestions=self.suggestions(game_id),
                    analysis_runs=self.audit_rows('analysis_runs',game_id),
                    record_history=[dict(seq=seq,kind=kind,id=rid,revision=rev,record=json.loads(payload),changed_at=ts)
                        for seq,kind,rid,rev,payload,ts in self.db.execute(
                            'SELECT seq,kind,id,revision,payload,changed_at FROM history WHERE game_id=? ORDER BY seq',(game_id,))],
                    reference_examples=self.audit_rows('reference_examples',game_id),
                    field_review_history=[dict(seq=seq,kind=k,id=i,field=f,**json.loads(p)) for seq,k,i,f,p in self.db.execute(
                        'SELECT seq,kind,id,field,payload FROM field_reviews WHERE game_id=? ORDER BY seq',(game_id,))],
                    suggestion_history=[dict(seq=seq,suggestion_seq=sid,**json.loads(p)) for seq,sid,p in self.db.execute(
                        'SELECT e.seq,e.suggestion_seq,e.payload FROM suggestion_events e JOIN suggestions s ON s.seq=e.suggestion_seq WHERE s.game_id=? ORDER BY e.seq',(game_id,))])
