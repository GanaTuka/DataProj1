"""Validated AI drafts; existing annotations always win over repeated model output."""
import json
from .initial import duplicate, parse_initial, proposals
from .schema import validate_record
from .review import backup


def parse_drafts(response,game,start,end,categories=None):
    if not isinstance(response,dict) or not isinstance(response.get('possessions'),list):
        raise ValueError('Initial output requires possessions[]')
    candidates=[];skipped=[]
    for index,raw in enumerate(response.get('possessions',[])):
        if not isinstance(raw,dict):
            skipped.append(dict(event=index,reason='Invalid possession object'));continue
        if raw.get('team',game['team'])!=game['team']:
            skipped.append(dict(event=index,reason='Team does not match selected match team'));continue
        if raw.get('live_status')!='live':
            skipped.append(dict(event=index,reason='Replay or uncertain live/team sequence'));continue
        base=dict(raw,shots=[])
        try:
            parent=parse_initial(dict(possessions=[base],clip_observations=response.get('clip_observations','')),game,start,end,draft=True,categories=categories)
        except (ValueError,TypeError,KeyError) as exc:
            skipped.append(dict(event=index,reason=str(exc)));continue
        candidates.extend(parent)
        shots=raw.get('shots')
        if not isinstance(shots,list):
            skipped.append(dict(event=index,reason='Initial shots must be an array'));continue
        for shot_index,shot in enumerate(shots):
            if not isinstance(shot,dict):
                skipped.append(dict(event=index,shot=shot_index,reason='Invalid shot object'));continue
            try:
                pair=parse_initial(dict(possessions=[dict(base,shots=[shot])],clip_observations=''),game,start,end,draft=True,categories=categories)
                candidates.extend(pair[1:])
            except (ValueError,TypeError,KeyError) as exc:
                skipped.append(dict(event=index,shot=shot_index,reason=str(exc)))
    return candidates,skipped


def boundary_match(item,existing,shared_shot=False):
    """Join clipped continuations only when they cover the shared video interval."""
    a=item.get('boundaries',{});b=existing.get('ai_boundaries',{})
    if not a or not b:return False
    row=item['record']
    overlap=min(row['end_s'],existing['end_s'])-max(row['start_s'],existing['start_s'])
    shared=min(a['clip_end_s'],b['clip_end_s'])-max(a['clip_start_s'],b['clip_start_s'])
    if overlap<=.5 or shared<=.5:return False
    if existing.get('team') and row.get('team') and existing['team']!=row['team']:return False
    same_start=a['start_known'] and b['start_known'] and abs(row['start_s']-existing['start_s'])<=.5
    same_end=a['end_known'] and b['end_known'] and abs(row['end_s']-existing['end_s'])<=.5
    continuation=(a.get('starts_before_clip') and b.get('ends_after_clip') and a['clip_start_s']>b['clip_start_s']) or (
        b.get('starts_before_clip') and a.get('ends_after_clip') and b['clip_start_s']>a['clip_start_s'])
    if a['start_known'] and b['start_known'] and not same_start:return False
    if a['end_known'] and b['end_known'] and not same_end:return False
    return same_start or same_end or shared_shot or (continuation and overlap>=shared-.25 and
        not (a.get('start_obscured') or a.get('end_obscured') or b.get('start_obscured') or b.get('end_obscured')))


def resolve_boundary(store,gid,item,existing,metadata):
    job=metadata.get('match_job_id');a=item.get('boundaries',{});b=existing.get('ai_boundaries',{})
    if not job or existing.get('ai_match_job_id')!=job or existing.get('ai_saved_revision')!=existing['revision'] or existing['status']!='draft':
        return 'Existing record preserved, including manual edits'
    if not a or not b:return 'Existing record preserved'
    if b['start_known'] and b['end_known']:return 'Existing complete boundaries preserved'
    row=dict(existing);bounds=dict(b)
    for side,field in (('start','start_s'),('end','end_s')):
        key=side+'_known'
        if a[key] and b[key] and abs(item['record'][field]-existing[field])>.5:
            return 'Conflicting observed boundaries; existing record preserved for editing'
        if a[key] and not b[key]:row[field]=item['record'][field];bounds[key]=True
        elif not a[key] and not b[key]:row[field]=(min if side=='start' else max)(row[field],item['record'][field])
    bounds['clip_start_s']=min(a['clip_start_s'],b['clip_start_s'])
    bounds['clip_end_s']=max(a['clip_end_s'],b['clip_end_s'])
    resolved=bounds['start_known'] and bounds['end_known']
    bounds.update(control_gain_s=row['start_s'] if bounds['start_known'] else None,
                  control_end_s=row['end_s'] if bounds['end_known'] else None,
                  starts_before_clip=not bounds['start_known'] and (a.get('starts_before_clip') or b.get('starts_before_clip')),
                  ends_after_clip=not bounds['end_known'] and (a.get('ends_after_clip') or b.get('ends_after_clip')))
    row.update(ai_boundaries=bounds,complete=None if resolved else False,ai_saved_revision=existing['revision']+1)
    if row['start_s']==existing['start_s'] and row['end_s']==existing['end_s'] and bounds==b:return 'Boundary still unresolved; edit incomplete draft'
    row['boundary_evidence']=[*existing.get('boundary_evidence',[]),dict(run_id=metadata.get('run_id'),bounds=a,previous=[existing['start_s'],existing['end_s']])]
    merged_moves=existing.get('dribble_sequence',[])[:]
    for move in item['record'].get('dribble_sequence',[]):
        if move not in merged_moves:merged_moves.append(move)
    row['dribble_sequence']=sorted(merged_moves,key=lambda m:m['video_s'] if m.get('video_s') is not None else float('inf'))
    row['ai_comment']+=(' Boundary endpoints recovered from overlapping video; labels remain unverified.' if resolved else ' Overlapping video extends this incomplete possession.')
    try:store._save_locked(gid,'possession',row,existing['revision'])
    except ValueError as exc:return 'Boundary update skipped: '+str(exc)
    return 'Boundary recovered' if resolved else 'Incomplete boundary extended'


def save_drafts_locked(store,gid,candidates,metadata):
    game=store.game(gid);mapping={};report=dict(possessions_saved=0,shots_saved=0,reused=[],skipped=[])
    deleted=[json.loads(p) for (p,) in store.db.execute('SELECT payload FROM history WHERE game_id=?',(gid,)) if json.loads(p).get('_deleted')]
    releases={}
    for candidate in candidates:
        if candidate['kind']=='shot':
            shot=candidate['record']
            releases.setdefault(shot['possession_id'],[]).append(shot['video_s'])
    existing_releases={}
    for shot in store.records(gid,'shot'):
        existing_releases.setdefault(shot['possession_id'],[]).append(shot['video_s'])
    used_shots=set()
    for item in sorted(candidates,key=lambda p:p['kind']!='possession'):
        kind=item['kind'];row=dict(item['record']);rid=row['id']
        def skip(reason):report['skipped'].append(dict(kind=kind,id=rid,reason=reason))
        if any(r.get('_kind')==kind and (r['id']==rid or duplicate(kind,row,r)) for r in deleted):
            skip('Previously deleted by user');continue
        if item.get('live_status_suggestion','live')!='live':
            skip('Live/team status uncertain');continue
        if kind=='possession' and not item.get('evidence',{}).get('team_evidence','').strip():
            skip('Missing selected-team evidence');continue
        if row.get('team',game['team'])!=game['team']:
            skip('Team does not match selected match team');continue
        if kind=='shot':
            parent=mapping.get(row['possession_id'])
            if not parent:
                skip('Parent possession unavailable or skipped');continue
            row['possession_id']=parent
        def same(r):
            if kind=='shot':
                if r['id'] in used_shots or r['possession_id']!=row['possession_id'] or not duplicate(kind,row,r):return False
                observed=dict(row,**{f['field_name']:f['suggested_value'] for f in item['fields']})
                return all(observed.get(k) in (None,'unknown') or r.get(k) in (None,'unknown',observed[k])
                           for k in ('player','attempt_kind'))
            if not metadata.get('match_job_id') or not r.get('ai_boundaries'):
                return abs(r['start_s']-row['start_s'])<=.5 and abs(r['end_s']-row['end_s'])<=.5
            common=any(abs(t-u)<=.35 for t in releases.get(rid,[]) for u in existing_releases.get(r['id'],[]))
            return boundary_match(item,r,common)
        matches=[r for r in store.records(gid,kind) if r['id']==rid or same(r)]
        if len(matches)>1:
            skip('Multiple matching records; cannot safely choose a link');continue
        if matches:
            existing=matches[0]
            if kind=='shot' and existing['possession_id']!=row['possession_id']:
                skip('Release already linked to a different possession; review control transition');continue
            if kind=='shot':used_shots.add(existing['id'])
            if existing['status']=='excluded':
                skip('Matching record was excluded by user');continue
            if kind=='possession':mapping[rid]=existing['id']
            reason=resolve_boundary(store,gid,item,existing,metadata) if kind=='possession' else 'Existing record preserved, including manual edits'
            from .result_review import retain_fields
            retain_fields(store,gid,item,existing['id'],metadata)
            report['reused'].append(dict(kind=kind,id=existing['id'],candidate_id=rid,reason=reason))
            continue
        row.update({f['field_name']:f['suggested_value'] for f in item['fields']})
        if kind=='shot':
            used_shots.add(rid)
            if row.get('attempt_kind')=='free_throw' or row.get('shot_type')=='free_throw':
                row.update(attempt_kind='free_throw',value=1,shot_type='free_throw')
            for f in item['fields']:
                if f['field_name']=='result' and f['suggested_value'] in ('made','missed'):
                    row.setdefault('outcome_interval',[f['evidence_start_s'],f['evidence_end_s']])
        row['live_status']=item.get('live_status_suggestion','live')
        row['ai_reported_fields']=[field['field_name'] for field in item['fields']]
        comments=[item['evidence']['note'],*item.get('flags',[])]
        comments.extend(f"{f['field_name']}: {f['uncertainty_reason']}" for f in item['fields'] if f.get('uncertainty_reason'))
        row.update(status='draft',annotator='AI draft · Gemini',team=game['team'],ai_generated=True,
                   ai_comment=' '.join(comments),ai_run_id=item.get('run_id',metadata.get('run_id')),ai_clip_path=item.get('clip_path',metadata.get('clip_path')),notes='')
        if metadata.get('match_job_id'):
            row.update(ai_match_job_id=metadata['match_job_id'],ai_saved_revision=1)
            if kind=='possession':row['ai_boundaries']=item.get('boundaries',{})
        try:
            validate_record(kind,row,game)
            store._save_locked(gid,kind,row,0)
        except ValueError as exc:
            skip(str(exc));continue
        from .result_review import retain_fields
        retain_fields(store,gid,item,rid,metadata)
        if kind=='possession':mapping[rid]=rid
        report['possessions_saved' if kind=='possession' else 'shots_saved']+=1
    return report


def save_pending_drafts(store,gid):
    rows=proposals(store,gid)
    candidates=[p for p in rows if p['status'] in ('pending','create_draft','saved_as_draft')]
    saved=backup(store)
    with store.db:
        store.db.execute('BEGIN IMMEDIATE')
        report=save_drafts_locked(store,gid,candidates,dict(run_id='pending_import'))
        skipped={r['id'] for r in report['skipped']}
        for p in candidates:
            if p['status']=='pending' and p['id'] not in skipped:
                store.db.execute("UPDATE initial_proposals SET status='saved_as_draft' WHERE seq=?",(p['seq'],))
                store.db.execute('INSERT INTO initial_proposal_events(proposal_seq,payload) VALUES (?,?)',
                    (p['seq'],json.dumps(dict(decision='saved_as_draft',backup=str(saved),report=report))))
    return report
