"""Blind continuous-passage references with frozen canonical draft predictions."""
import hashlib
import json
import math

from .plays import eligible
from .video import file_hash


def append_once(store,gid,record):
    with store.db:
        cur=store.db.execute("""INSERT INTO analysis_runs(game_id,payload) SELECT ?,? WHERE NOT EXISTS
            (SELECT 1 FROM analysis_runs WHERE game_id=? AND json_extract(payload,'$.run_id')=?)""",
            (gid,json.dumps(record,allow_nan=False),gid,record['run_id']))
    return cur.rowcount==1


def freeze(store,gid,start,end):
    game=store.game(gid)
    if not 0<=start<end<=game['duration_s']:raise ValueError('Passage must be inside the original match')
    fingerprint=file_hash(game['video_path'])
    key=hashlib.sha256(json.dumps(['reference-passage-v1',gid,fingerprint,float(start),float(end)]).encode()).hexdigest()
    parents={p['id']:p for p in store.records(gid,'possession') if eligible(p)}
    predictions=[dict(id=s['id'],video_s=s['video_s'],result=s['result'],team=parents[s['possession_id']].get('team'),
                      revision=s['revision']) for s in store.records(gid,'shot') if eligible(s)
                 and s['possession_id'] in parents and start<=s['video_s']<end]
    record=dict(workflow='reference_passage_v1',source_sha256=fingerprint,status='frozen',run_id=key,match_id=gid,interval=[start,end],
                population='canonical attempts at freeze time',predictions=predictions)
    append_once(store,gid,record)
    return key


def submit_reference(store,gid,passage_id,reviewer,attempts):
    if not reviewer.strip():raise ValueError('Enter an annotator identifier')
    row=store.db.execute("""SELECT payload FROM analysis_runs WHERE game_id=? AND json_extract(payload,'$.run_id')=?
        AND json_extract(payload,'$.workflow')='reference_passage_v1'""",(gid,passage_id)).fetchone()
    if not row:raise ValueError('Unknown frozen passage')
    a,b=json.loads(row[0])['interval']
    game=store.game(gid)
    for ref in attempts:
        if not isinstance(ref.get('video_s'),(float,int)) or not math.isfinite(ref['video_s']) or not a<=ref['video_s']<b:
            raise ValueError('Reference release must fall inside the passage')
        if ref.get('team') not in (game['team'],game['opponent'],'unknown') or ref.get('result') not in ('made','missed','blocked','unknown'):
            raise ValueError('Use a registered team or unknown and a supported outcome')
    key=hashlib.sha256(json.dumps([passage_id,reviewer.strip(),attempts],sort_keys=True).encode()).hexdigest()
    return append_once(store,gid,dict(workflow='passage_reference_v1',status='submitted',run_id=key,
                       parent_run_id=passage_id,reviewer=reviewer.strip(),reference_attempts=attempts))
