"""SQLite persistence, atomic revisions, and an append-only change history."""
import json
import sqlite3
from pathlib import Path
from .schema import validate_game, validate_record


class Store:
    def __init__(self, path="data/project.sqlite"):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript('''
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS review_sources(
          seq INTEGER PRIMARY KEY, game_id TEXT, kind TEXT, path TEXT, sha256 TEXT, backup TEXT,
          created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS field_reviews(
          seq INTEGER PRIMARY KEY, game_id TEXT, kind TEXT, id TEXT, field TEXT,
          payload TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS suggestions(
          seq INTEGER PRIMARY KEY, game_id TEXT, kind TEXT, id TEXT, field TEXT,
          payload TEXT, status TEXT DEFAULT 'pending', created_at TEXT DEFAULT CURRENT_TIMESTAMP);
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

    def games(self):
        return [json.loads(r[0]) for r in self.db.execute("SELECT payload FROM games ORDER BY id")]

    def game(self, game_id):
        r = self.db.execute("SELECT payload FROM games WHERE id=?", (game_id,)).fetchone()
        if not r:
            raise ValueError("Unknown game ID")
        return json.loads(r[0])

    def records(self, game_id, kind):
        return [dict(json.loads(p), revision=v) for p, v in self.db.execute(
            "SELECT payload,revision FROM records WHERE game_id=? AND kind=? ORDER BY id", (game_id, kind))]

    def save(self, game_id, kind, row, expected_revision=0):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return self._save_locked(game_id, kind, row, expected_revision)

    def _save_locked(self, game_id, kind, row, expected_revision=0):
        row = {k: v for k, v in row.items() if k != "revision"}
        game = self.game(game_id)
        validate_record(kind, row, game)
        prior = self.db.execute("SELECT revision FROM records WHERE game_id=? AND kind=? AND id=?",
                                (game_id, kind, row["id"])).fetchone()
        revision = prior[0] if prior else 0
        if revision != expected_revision:
            raise ValueError("Record changed or ID exists. Reload before saving.")
        if kind == "shot":
            parents = {p["id"]: p for p in self.records(game_id, "possession")}
            p = parents.get(row["possession_id"])
            if not p:
                raise ValueError("Create the linked possession first")
            if not p["start_s"] <= row["video_s"] <= p["end_s"]:
                raise ValueError("Shot time is outside its possession")
        else:
            for s in self.records(game_id, "shot"):
                if s["possession_id"] == row["id"] and not row["start_s"] <= s["video_s"] <= row["end_s"]:
                    raise ValueError("New possession times exclude a linked shot; correct the shot first")
        encoded = json.dumps(row, ensure_ascii=False, allow_nan=False)
        self.db.execute("INSERT OR REPLACE INTO records VALUES (?,?,?,?,?)",
                        (game_id, kind, row["id"], encoded, revision + 1))
        self.db.execute("INSERT INTO history(game_id,kind,id,revision,payload) VALUES (?,?,?,?,?)",
                        (game_id, kind, row["id"], revision + 1, encoded))
        return revision + 1

    def field_reviews(self, game_id):
        latest = {}
        for kind, rid, field, payload in self.db.execute(
                "SELECT kind,id,field,payload FROM field_reviews WHERE game_id=? ORDER BY seq", (game_id,)):
            latest[(kind, rid, field)] = dict(json.loads(payload), kind=kind, id=rid, field=field)
        return list(latest.values())

    def suggestions(self, game_id):
        return [dict(json.loads(payload), seq=seq, kind=kind, id=rid, field=field, status=status)
                for seq, kind, rid, field, payload, status in self.db.execute(
                    "SELECT seq,kind,id,field,payload,status FROM suggestions WHERE game_id=? ORDER BY seq", (game_id,))]

    def _evidence(self, game_id, kind, rid, field, start_s, end_s, reviewer, note):
        from .review import FIELDS
        from .schema import number, text
        if kind not in FIELDS or field not in FIELDS[kind]:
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
        if end_s < parent['start_s'] or start_s > parent['end_s']:
            raise ValueError("Evidence must overlap this possession")
        return row, dict(start_s=start_s, end_s=end_s, video_path=game['video_path'],
                         reviewer=reviewer, note=note, method='continuous_video_review')

    def add_suggestion(self, game_id, kind, rid, field, value, start_s, end_s, reviewer, note, source='reviewer'):
        if source not in ('AI', 'reviewer'): raise ValueError("Unknown suggestion source")
        row, evidence = self._evidence(game_id, kind, rid, field, start_s, end_s, reviewer, note)
        # Validate proposed type and category without writing confirmed labels. Cross-field
        # constraints (e.g. zone + value) are validated again on human acceptance.
        from .review import FIELDS
        from .schema import ACTIONS, ENDINGS, ZONES, SHOT_TYPES, PRESSURES, RESULTS, number
        choices = dict(action=ACTIONS, ending=ENDINGS, zone=ZONES, shot_type=SHOT_TYPES,
                       pressure=PRESSURES, result=RESULTS, player=[*self.game(game_id)['roster'], 'unknown'])
        if field in choices and value not in choices[field]: raise ValueError("Invalid suggested label")
        if field == 'complete' and type(value) is not bool: raise ValueError("Expected boolean")
        if field in ('start_s','end_s','video_s'): number(value,field,0,self.game(game_id)['duration_s'])
        if field == 'points' and value is not None:
            number(value,field)
            if int(value)!=value: raise ValueError("Points must be whole numbers")
        if field == 'value' and value not in (None,1,2): raise ValueError("Shot value must be 1, 2 or blank")
        if field == 'shot_clock_s' and value is not None:number(value,field,0,12)
        if field == 'game_clock' and value:
            from .review import valid_clock
            if not valid_clock(value): raise ValueError("Invalid game clock")
        if field == 'possession_id' and value not in [p['id'] for p in self.records(game_id,'possession')]:
            raise ValueError("Unknown possession link")
        payload = dict(value=value, baseline=row.get(field), revision=row['revision'], evidence=evidence, source=source)
        with self.db:
            cur=self.db.execute("INSERT INTO suggestions(game_id,kind,id,field,payload) VALUES(?,?,?,?,?)",
                                (game_id,kind,rid,field,json.dumps(payload,ensure_ascii=False,allow_nan=False)))
        return cur.lastrowid

    def review_field(self, game_id, kind, rid, field, status, start_s, end_s, reviewer, note, expected_revision, suggestion_seq=None):
        if status not in ('confirmed','kept_unknown','rejected','accepted'): raise ValueError("Invalid review decision")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row, evidence=self._evidence(game_id,kind,rid,field,start_s,end_s,reviewer,note)
            if row['revision']!=expected_revision:raise ValueError("Annotation changed; reload before reviewing")
            proposal=None
            if suggestion_seq is not None:
                proposal=next((p for p in self.suggestions(game_id) if p['seq']==suggestion_seq and p['kind']==kind and p['id']==rid and p['field']==field),None)
                if not proposal or proposal['status']!='pending':raise ValueError("Suggestion is no longer pending")
            if status in ('accepted','rejected') and proposal is None:raise ValueError("Choose a pending suggestion")
            if status=='accepted':
                if proposal['revision']!=row['revision'] or proposal['baseline']!=row.get(field):
                    raise ValueError("Stale suggestion: label changed; create a new proposal after review")
                row[field]=proposal['value']
                # Human field acceptance never verifies the annotation.
                row['status']='draft'
                revision=self._save_locked(game_id,kind,row,expected_revision)
            else:revision=row['revision']
            if status=='confirmed':
                from .review import blank
                if blank(row.get(field)) or (field=='complete' and not row[field]):
                    raise ValueError("Use Keep unknown for unresolved/incomplete labels")
            if status=='kept_unknown':
                from .review import blank
                if not blank(row.get(field)) and not (field=='complete' and row[field] is False):
                    raise ValueError("Keep unknown applies to unknown or incomplete values")
            if proposal:
                self.db.execute("UPDATE suggestions SET status=? WHERE seq=?",(status,suggestion_seq))
            if status!='rejected':
                payload=dict(status='confirmed' if status=='accepted' else status,label=row.get(field),revision=revision,evidence=evidence,suggestion_seq=suggestion_seq)
                self.db.execute("INSERT INTO field_reviews(game_id,kind,id,field,payload) VALUES(?,?,?,?,?)",
                    (game_id,kind,rid,field,json.dumps(payload,ensure_ascii=False,allow_nan=False)))

    def export(self, game_id):
        return dict(game=self.game(game_id), shots=self.records(game_id, "shot"),
                    possessions=self.records(game_id, "possession"),
                    field_reviews=self.field_reviews(game_id), suggestions=self.suggestions(game_id))
