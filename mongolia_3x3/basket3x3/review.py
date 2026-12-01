"""Second-pass review: lossless CSV intake, deterministic flags and export checks.

Flags never infer labels. Suggestions must cite a continuously reviewed video interval.
"""
import csv
import hashlib
import io
import json
import math
import shutil
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from .schema import validate_record

FIELDS = {
    'possession': ('start_s', 'end_s', 'primary_action', 'action_sequence', 'dribble_move', 'ending', 'complete', 'points', 'score_before', 'score_after', 'live_status', 'replay_of'),
    'shot': ('possession_id', 'video_s', 'player', 'value', 'zone', 'shot_type', 'dribble_move', 'pressure', 'result', 'game_clock', 'shot_clock_s', 'live_status', 'replay_of'),
}
ENUMS = {'live_status','primary_action','dribble_move','action','ending','player','zone','shot_type','pressure','result'}
NUMBERS = {'start_s','end_s','points','video_s','value','shot_clock_s','score_before','score_after'}


def blank(value):
    return value is None or (isinstance(value, str) and value.strip().lower() in ('', 'unknown', 'null', 'none', 'nan'))


def backup(store, files=(), root='outputs/backups'):
    out = Path(root) / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    out.mkdir(parents=True)
    with sqlite3.connect(out / 'project.sqlite') as dst:
        store.db.backup(dst)
    for i, p in enumerate(files):
        p = Path(p)
        shutil.copy2(p, out / f'{i}_{p.name}')
    return out


def read_csv(path, kind):
    """Never coerce IDs through numbers, blank points through zero or bool through truthiness."""
    with Path(path).open(encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError('Missing or duplicate CSV headers')
        required = {'id','status','annotator',*FIELDS[kind]} - {'game_clock','shot_clock_s','primary_action','action_sequence','dribble_move','live_status','replay_of','score_before','score_after'}
        if not required <= set(reader.fieldnames):
            raise ValueError(f'{kind}: missing columns {sorted(required-set(reader.fieldnames))}')
        rows=[]
        for line, row in enumerate(reader, 2):
            if None in row or any(v is None for v in row.values()):
                raise ValueError(f'{kind} CSV line {line}: malformed row')
            for field in ('dribble_sequence','ai_reported_fields','ai_boundaries','boundary_evidence','release_interval','outcome_interval'):
                if field in row:
                    if not row[field]:row.pop(field)
                    else:
                        try:row[field]=json.loads(row[field])
                        except ValueError:
                            # Earlier exports used Python's representation for nested metadata.
                            import ast
                            try:row[field]=ast.literal_eval(row[field])
                            except (ValueError,SyntaxError):raise ValueError(f'Invalid structured {field} on line {line}') from None
                        expected=dict if field=='ai_boundaries' else list
                        if not isinstance(row[field],expected):raise ValueError(f'Invalid {field} on line {line}')
            for field in ('waved_off','human_edited','ai_generated','attempts_complete'):
                if field in row:
                    flag=row[field].strip().lower()
                    if flag not in ('true','false','1','0',''):raise ValueError(f'Invalid {field} on line {line}')
                    if flag:row[field]=flag in ('true','1')
                    else:row.pop(field)
            for field in ('awarded_points','potential_value','play_points','known_points','scoring_conflict','attempt_id'):
                row.pop(field,None)
            for field in NUMBERS & row.keys():
                value = row[field].strip()
                row[field] = None if blank(value) else float(value)
                if row[field] is not None and not math.isfinite(row[field]):
                    raise ValueError(f'Non-finite {field} on line {line}')
            if kind == 'possession':
                val=row['complete'].strip().lower()
                if val not in ('true','false','1','0',''):raise ValueError(f'Invalid complete on line {line}')
                row['complete']=None if val=='' else val in ('true','1')
            for field in ('primary_action','action_sequence','dribble_move','live_status','replay_of'):
                if field in row and row[field]=='':row.pop(field)
            for field in ENUMS & row.keys():
                if blank(row[field]): row[field]='unknown'
            if 'revision' in row:
                value=row.pop('revision')
                if value and (not value.isdigit() or int(value)<1):raise ValueError('Invalid revision')
            rows.append(row)
    return rows


def validate_bundle(game, possessions, shots):
    issues=[]
    def add(level, kind, rid, field, message):
        issues.append(dict(level=level,kind=kind,id=rid,field=field,message=message))
    parents={p['id']:p for p in possessions if p.get('id')}
    for kind, rows in [('possession', possessions),('shot',shots)]:
        counts=Counter(r.get('id') for r in rows)
        for rid,count in counts.items():
            if count>1:add('error',kind,rid,'id','Duplicate ID / rows')
        for r in rows:
            rid=r.get('id','')
            if r.get('replay_of') and (r['replay_of']==rid or r['replay_of'] not in counts):
                add('error',kind,rid,'replay_of','Replay link must reference a different existing event of the same kind')
            try:validate_record(kind,r,game)
            except (ValueError, TypeError) as e:add('error',kind,rid,'record',str(e))
            if kind=='possession' and r.get('team') not in (None,'','unknown',game.get('team')) and r.get('status')!='excluded':
                add('warning',kind,rid,'team','Possible opponent possession')
            if kind=='shot':
                from .plays import awarded,eligible
                if eligible(r):
                    if r.get('attempt_kind')=='free_throw' and r.get('value') not in (1,None):
                        add('warning',kind,rid,'value','Free throw conflicts with recorded attempt value')
                    if 'awarded_points' in r and r['awarded_points']!=awarded(r):
                        add('warning',kind,rid,'awarded_points','Recorded attempt points disagree with result or release location')
                p=parents.get(r.get('possession_id'))
                if not p:add('error',kind,rid,'possession_id','Missing possession link')
                elif all(isinstance(v,(int,float)) for v in [p.get('start_s'),p.get('end_s'),r.get('video_s')]):
                    if not p['start_s']<=r['video_s']<=p['end_s']:add('error',kind,rid,'video_s','Shot outside possession interval')
                clock=r.get('game_clock')
                if clock and not valid_clock(clock):add('error',kind,rid,'game_clock','Use M:SS or seconds (including tenths)')
    intervals=defaultdict(list)
    for p in possessions:intervals[(p.get('start_s'),p.get('end_s'))].append(p.get('id'))
    for ids in intervals.values():
        if len(ids)>1:
            for rid in ids:add('warning','possession',rid,'duplicate_event',f'Possible duplicate possession interval: {ids}')
    # Same release/player/parent under different IDs is suspicious, not silently merged.
    fingerprints=defaultdict(list)
    for s in shots:
        fingerprints[(s.get('possession_id'),s.get('video_s'),s.get('player'))].append(s.get('id'))
    for ids in fingerprints.values():
        if len(ids)>1:
            for rid in ids:add('warning','shot',rid,'duplicate_event',f'Possible duplicate event: {ids}')
    for p in possessions:
        linked=[s for s in shots if s.get('possession_id')==p.get('id') and s.get('status')!='excluded']
        if p.get('status')=='excluded':continue
        if p.get('score_before') is not None and p.get('score_after') is not None and p.get('points') is not None:
            before,after=p['score_before'],p['score_after']
            if all(isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) for v in (before,after,p['points'])) and after-before!=p['points']:
                add('warning','possession',p['id'],'points','Observed score change conflicts with points; review score scope, free throws and timing')
        if p.get('live_status','unknown')!='live' and not game.get('synthetic'):
            add('warning','possession',p['id'],'live_status','Live/replay/cut status needs review; do not count replay events twice')
        if p.get('replay_of'):add('warning','possession',p['id'],'duplicate_event','Possible replay of '+str(p['replay_of']))
        from .plays import eligible,awarded
        linked=[s for s in linked if eligible(s)]
        made=[s for s in linked if s.get('result')=='made']
        fg=sum(awarded(s) or 0 for s in made)
        pts=p.get('points')
        if pts is not None and isinstance(pts,(int,float)) and fg>pts:
            add('error','possession',p['id'],'points','Made field-goal points exceed possession points')
        if sum(s.get('attempt_kind','field_goal')=='field_goal' for s in made)>1:add('error','possession',p['id'],'outcomes','Multiple made field goals in one possession; review links/replays')
        if p.get('ending')=='defensive_rebound' and made:
            add('error','possession',p['id'],'outcomes','Defensive-rebound ending conflicts with linked made field goal')
        if p.get('ending')=='made_basket' and linked and not made:
            add('warning','possession',p['id'],'outcomes','Made-basket ending has no linked made outcome')
        if p.get('ending')=='made_basket' and pts==0:
            add('error','possession',p['id'],'points','Made-basket ending cannot have zero points')
        if p.get('ending') in ('defensive_rebound','made_basket') and not linked:
            add('warning','possession',p['id'],'missing_shot','Suspected missing shot: no active linked shot; inspect video before adding')
    for shot in shots:
        if shot.get('shot_type')=='catch_and_shoot' and shot.get('dribble_move') in ('step_back','pull_back_dribble'):
            add('warning','shot',shot['id'],'mechanics','Catch-and-shoot with a dribble move: inspect whether a dribble intervened after the catch')
        if shot.get('live_status') in ('unknown','replay','interrupted'):
            add('warning','shot',shot['id'],'live_status','Uncertain live/replay status; do not count a replay again')
        if shot.get('replay_of'):
            add('warning','shot',shot['id'],'duplicate_event','Possible replay of '+str(shot['replay_of']))
    return issues


def valid_clock(value):
    try:
        parts=str(value).split(':')
        if len(parts)==2:return parts[0].isdigit() and 0<=int(parts[0])<=10 and 0<=float(parts[1])<60 and (int(parts[0])<10 or float(parts[1])==0)
        return len(parts)==1 and 0<=float(parts[0])<=600 and math.isfinite(float(parts[0]))
    except ValueError:return False


def queue(store,gid):
    game=store.game(gid); ps=store.records(gid,'possession'); ss=store.records(gid,'shot')
    states={(r['kind'],r['id'],r['field']):r for r in store.field_reviews(gid)}
    items={}
    for kind,rows in [('possession',ps),('shot',ss)]:
        for r in rows:
            if r['status']=='excluded':continue
            flags=[]
            for field in FIELDS[kind]:
                if field in ('replay_of','score_before','score_after') and blank(r.get(field)):continue
                from .schema import primary_action
                value=primary_action(r) if field=='primary_action' else r.get(field)
                state=states.get((kind,r['id'],field))
                current=state and state['label']==value
                if blank(value) or (field=='complete' and value is not True):
                    flags.append(dict(field=field,reason='Incomplete possession' if field=='complete' else 'Blank / unknown',status='unresolved'))
                elif r['status']!='verified' and not (current and state['status'] in ('confirmed','human_accepted','human_edited')):
                    flags.append(dict(field=field,reason='Needs second-pass confirmation',status='unresolved'))
            items[(kind,r['id'])]=dict(kind=kind,id=r['id'],possession_id=r['id'] if kind=='possession' else r['possession_id'],flags=flags)
    for problem in validate_bundle(game,ps,ss):
        item=items.get((problem['kind'],problem['id']))
        if item:item['flags'].append(dict(field=problem['field'],reason=problem['message'],status=problem['level']))
    for proposal in store.suggestions(gid):
        if proposal['status']=='pending':
            item=items.get((proposal['kind'],proposal['id']))
            if item:item['flags'].append(dict(field=proposal['field'],reason='Model disagreement' if proposal.get('disagreement') else 'Pending suggestion',status='pending'))
    parent_order={p['id']:p['start_s'] for p in ps}
    result=[i for i in items.values() if i['flags']]
    return sorted(result,key=lambda i:(parent_order.get(i['possession_id'],math.inf),i['kind']!='possession',i['id']))


def import_csvs(store,gid,possessions_path,shots_path):
    saved=backup(store,[possessions_path,shots_path])
    ps=read_csv(possessions_path,'possession');ss=read_csv(shots_path,'shot')
    game=store.game(gid)
    issues=validate_bundle(game,ps,ss)
    # Existing labels are immutable through intake; conflicts go back to the explicit editor.
    def comparable(row):
        from .schema import primary_action
        result={k:v for k,v in row.items() if k!='revision'}
        result.setdefault('notes','')
        if 'start_s' in row:result['primary_action']=primary_action(row)
        else:
            result.setdefault('game_clock','');result.setdefault('shot_clock_s',None)
        for field,default in [('action_sequence',''),('dribble_move','unknown'),('live_status','unknown'),('replay_of',''),('score_before',None),('score_after',None)]:
            result.setdefault(field,default)
        return result
    additions=[];same=0
    for kind,rows in [('possession',ps),('shot',ss)]:
        existing={r['id']:r for r in store.records(gid,kind)}
        for r in rows:
            old=existing.get(r['id'])
            if old:
                if comparable(old)!=comparable(r):
                    issues.append(dict(level='error',kind=kind,id=r['id'],field='record',message='CSV conflicts with existing labels; no overwrite performed'))
                else:same+=1
            else:additions.append((kind,r))
    merged={kind:{r['id']:r for r in store.records(gid,kind)} for kind in ('possession','shot')}
    for kind,r in additions:merged[kind][r['id']]=r
    issues+=validate_bundle(game,list(merged['possession'].values()),list(merged['shot'].values()))
    issues=list({json.dumps(i,sort_keys=True):i for i in issues}.values())
    if any(i['level']=='error' for i in issues):return dict(imported=0,unchanged=same,backup=str(saved),issues=issues)
    with store.db:
        store.db.execute('BEGIN IMMEDIATE')
        for kind,r in additions:store._save_locked(gid,kind,r,0)
        for kind,path in [('possession',possessions_path),('shot',shots_path)]:
            raw=Path(path).read_bytes()
            store.db.execute('INSERT INTO review_sources(game_id,kind,path,sha256,backup) VALUES(?,?,?,?,?)',(gid,kind,str(Path(path).resolve()),hashlib.sha256(raw).hexdigest(),str(saved)))
    return dict(imported=len(additions),unchanged=same,backup=str(saved),issues=issues)


def csv_text(rows,kind):
    keys=list(dict.fromkeys(['id',*FIELDS[kind],'status','annotator','notes','revision',*(k for r in rows for k in r)]))
    if kind=='possession':
        from .schema import primary_action
        rows=[dict(r,primary_action=primary_action(r)) for r in rows]
    out=io.StringIO();w=csv.DictWriter(out,fieldnames=keys);w.writeheader();w.writerows({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v for k,v in r.items()} for r in rows)
    return out.getvalue()
