"""Autonomous storage boundary. Never open a legacy database as a prediction store."""
import hashlib
import json
import sqlite3
from pathlib import Path

DB=Path('data/autonomous.sqlite')
APP_ID=0x33424121
REGISTRATION=('id','title','team','opponent','roster','kit_colors','source_url','video_path')


def connect(path=DB):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path,timeout=30)
    db.row_factory=sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    if db.execute("select 1 from sqlite_master where type='table'").fetchone() and db.execute('pragma application_id').fetchone()[0]!=APP_ID:
        db.close()
        raise ValueError('Wrong database generation. Supply an autonomous database.')
    db.executescript(f"""PRAGMA application_id={APP_ID};
    CREATE TABLE IF NOT EXISTS matches(id TEXT PRIMARY KEY,metadata TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,match_id TEXT REFERENCES matches(id),
      config TEXT NOT NULL,status TEXT NOT NULL,issue TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS evidence(run TEXT REFERENCES runs(id),stage TEXT,unit TEXT,
      payload TEXT NOT NULL,elapsed REAL NOT NULL,PRIMARY KEY(run,stage,unit));
    CREATE TABLE IF NOT EXISTS split_groups(source TEXT PRIMARY KEY,name TEXT);
    CREATE TABLE IF NOT EXISTS failures(seq INTEGER PRIMARY KEY,run TEXT REFERENCES runs(id),
      stage TEXT, unit TEXT, error TEXT, elapsed REAL, created TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS migrations(source TEXT PRIMARY KEY);
    """)
    return db


def register(db,game):
    data={k:game[k] for k in REGISTRATION if k in game}
    for key in ('id','title','team','opponent','video_path'):
        if not isinstance(data.get(key),str) or not data[key].strip():raise ValueError('Missing '+key)
    if data['team']==data['opponent']:raise ValueError('Teams must differ')
    with db:db.execute('INSERT INTO matches VALUES(?,?)',(data['id'],json.dumps(data)))


def records(db,run,stage):
    return [json.loads(r[0]) for r in db.execute('select payload from evidence where run=? and stage=? order by rowid',(run,stage))]


def bundle(db,run):
    row=db.execute('select * from runs where id=?',(run,)).fetchone()
    if row is None:raise ValueError('Unknown generation')
    return dict(version='autonomous_v2_1',generation=dict(row),failures=[dict(x) for x in db.execute('select * from failures where run=? order by seq',(run,))],evidence=[dict(stage=r[0],unit=r[1],
        payload=json.loads(r[2]),elapsed_s=r[3]) for r in db.execute('select stage,unit,payload,elapsed from evidence where run=? order by rowid',(run,))])


def identity(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,allow_nan=False).encode()).hexdigest()
