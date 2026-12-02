"""One-way allowlist import. All historical event values stay outside production."""
import json
import sqlite3
from pathlib import Path
from .generation import connect,register,DB
from .video import file_hash


def migrate(source='data/project.sqlite', target=DB, archive='data/quarantine'):
    src=Path(source).resolve()
    if src==Path(target).resolve():raise ValueError('Use a separate active database')
    archive=Path(archive);archive.mkdir(mode=0o700,parents=True,exist_ok=True)
    import tempfile
    with tempfile.NamedTemporaryFile(dir=archive,suffix='.sqlite',delete=False) as f:tmp=Path(f.name)
    with sqlite3.connect(src.as_uri()+'?mode=ro',uri=True) as old, sqlite3.connect(tmp) as snap:
        old.backup(snap)
        if snap.execute('pragma integrity_check').fetchone()!=('ok',):raise ValueError('Invalid snapshot')
    digest=file_hash(tmp)
    copy=archive/(digest+'.sqlite')
    tmp.replace(copy)
    with sqlite3.connect(copy.resolve().as_uri()+'?mode=ro',uri=True) as s:
        counts={name:s.execute('select count(*) from "'+name.replace('"','""')+'"').fetchone()[0]
                for name, in s.execute("select name from sqlite_master where type='table'")}
        impact=[]
        for gid,kind,rid,payload in s.execute('select game_id,kind,id,payload from records'):
            row=json.loads(payload)
            versions=[json.loads(r[0]) for r in s.execute('select payload from history where game_id=? and kind=? and id=? order by seq',(gid,kind,rid))]
            ai=any(v.get('ai_generated') or 'gemini' in str(v.get('annotator','')).lower() for v in [row,*versions])
            edits=any(v.get('human_edited') for v in [row,*versions])
            changed=sorted({k for before,after in zip(versions,versions[1:]) for k in before.keys()|after.keys() if before.get(k)!=after.get(k)})
            impact.append(dict(match=gid,kind=kind,id=rid,ai_lineage=bool(ai),human_edits=edits,
                        changed_fields=changed,revision_count=len(versions),disposition='quarantined'))
        games=[json.loads(r[0]) for r in s.execute('select payload from games')]
        report=dict(snapshot_sha256=digest,table_counts=counts,records=impact,
                    field_reviews=counts.get('field_reviews',0),suggestions=counts.get('suggestions',0))
        (archive/(digest+'.impact.json')).write_text(json.dumps(report,indent=2))
        # Reference material remains outside the production path. Eligibility requires independent adjudication.
        refs=[json.loads(r[0]) for r in s.execute('select payload from reference_examples')]
        (archive/(digest+'.references.json')).write_text(json.dumps(refs))
    db=connect(target)
    try:
        if not db.execute('select 1 from migrations where source=?',(digest,)).fetchone():
            with db:
                for game in games:
                    if game.get('synthetic'):continue
                    from .generation import REGISTRATION
                    data={k:game[k] for k in REGISTRATION if k in game}
                    db.execute('insert into matches values(?,?) on conflict(id) do nothing',(data['id'],json.dumps(data)))
                db.execute('insert into migrations values(?)',(digest,))
    finally:db.close()
    return dict(backup=str(copy),counts=counts,quarantined=len(impact),mixed=sum(i['ai_lineage'] and i['human_edits'] for i in impact))

if __name__=='__main__':print(json.dumps(migrate(),indent=2))
