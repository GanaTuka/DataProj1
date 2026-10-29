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
        row = {k: v for k, v in row.items() if k != "revision"}
        game = self.game(game_id)
        validate_record(kind, row, game)
        with self.db:
            # Lock before reading the current version or linked records.
            self.db.execute("BEGIN IMMEDIATE")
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

    def export(self, game_id):
        return dict(game=self.game(game_id), shots=self.records(game_id, "shot"),
                    possessions=self.records(game_id, "possession"))
