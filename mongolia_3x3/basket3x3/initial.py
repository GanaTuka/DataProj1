"""Initial event proposals stay outside annotation records until explicit human review."""
import hashlib
import json
from .schema import validate_record, number, text
from .inference import validate_response
from .review import validate_bundle

PROPOSED_FIELDS={
    'possession':{'primary_action','action_sequence','dribble_move','ending','points','complete'},
    'shot':{'player','value','zone','shot_type','dribble_move','pressure','result','game_clock','shot_clock_s'},
}
REQUIRED_FIELDS={'possession':{'primary_action','action_sequence','dribble_move'},'shot':{'shot_type','dribble_move'}}


def _id(gid,kind,start,end=None):
    value=f'{gid}:{kind}:{start:.3f}:{end if end is not None else ""}'
    return 'ai_'+('p_' if kind=='possession' else 's_')+hashlib.sha256(value.encode()).hexdigest()[:20]


def skeleton(kind,rid,start,end=None,parent=None,partial=False):
    base=dict(id=rid,status='draft',annotator='AI proposal awaiting human field review',notes='')
    if kind=='possession':return dict(base,start_s=start,end_s=end,action='unknown',primary_action='unknown',
        action_sequence='',dribble_move='unknown',ending='unknown',points=None,complete=False if partial else None,live_status='unknown')
    return dict(base,possession_id=parent,video_s=start,player='unknown',value=None,zone='unknown',
        shot_type='unknown',dribble_move='unknown',pressure='unknown',result='unknown',game_clock='',shot_clock_s=None,live_status='unknown')


def parse_initial(response,game,start,end,*,draft=False,categories=None):
    if not isinstance(response,dict) or not isinstance(response.get('possessions'),list):raise ValueError('Initial output requires possessions[]')
    if not isinstance(response.get('clip_observations'),str):raise ValueError('Initial output requires clip_observations')
    proposals=[];seen=set()
    def fields(raw,kind,row,lo,hi,partial=False):
        values=raw.get('fields')
        if not isinstance(values,list):raise ValueError('Proposed fields must be an array')
        names=[v.get('field_name') for v in values if isinstance(v,dict)]
        if len(names)!=len(values) or len(set(names))!=len(names):raise ValueError('Missing or duplicate initial fields')
        missing=REQUIRED_FIELDS[kind]-set(names)
        if missing and not draft:raise ValueError(f'{kind} {row["id"]}: missing required fields: {", ".join(sorted(missing))}. Response retained in run audit; use unknown with evidence when uncertain.')
        if not set(names)<=PROPOSED_FIELDS[kind]:raise ValueError('Unsupported field in initial proposal')
        items=[dict(v,kind=kind,record_id=row['id']) for v in values]
        # Human review is application policy. A model cannot waive it for a draft.
        for item in items:
            if item.get('needs_review') is False:
                item['needs_review']=True
        invalid={}
        if draft:
            from .schema import ACTIONS,DRIBBLE_MOVES,SHOT_TYPES,ENDINGS,RESULTS,ZONES,PRESSURES
            options=dict(primary_action=ACTIONS,dribble_move=DRIBBLE_MOVES,shot_type=SHOT_TYPES,ending=ENDINGS,
                         result=RESULTS,zone=ZONES,pressure=PRESSURES,player=[*game['roster'],'unknown'])
            for item in items:
                name=item['field_name']
                if name in options and item.get('suggested_value') not in options[name]:
                    invalid[name]=item.get('suggested_value')
                    item.update(suggested_value='unknown',uncertainty_reason='Model returned an unsupported '+name+' label.')
        items=validate_response(dict(suggestions=items),{(kind,row['id']):row},start,end,1,categories)
        for item in items:
            if item['field_name'] in invalid:item['candidate_label']=invalid[item['field_name']]
            if not (kind=='shot' and item['field_name']=='result') and (item['evidence_end_s']<=lo or item['evidence_start_s']>=hi):raise ValueError('Field evidence does not overlap the proposed possession')
            if partial and item['field_name']=='primary_action':
                item.update(suggested_value='unknown',uncertainty_reason='Full possession is outside this clip; primary action requires wider context.')
            if partial and item['field_name']=='complete':item['suggested_value']=False
        projected=dict(row,**{v['field_name']:v['suggested_value'] for v in items})
        if draft and kind=='shot':
            from .plays import potential_value
            implied=potential_value(projected)
            if projected.get('attempt_kind')=='free_throw' or (projected.get('value') is not None and implied!=projected['value']):
                for field in items:
                    if field['field_name']=='value' and field['suggested_value']!=implied:
                        field.update(suggested_value=implied,uncertainty_reason='Potential points follow the attempt kind and release location.')
                projected['value']=implied
        validate_record(kind,projected,game)
        return items,projected
    for raw in response['possessions']:
        if not isinstance(raw,dict):raise ValueError('Invalid initial possession')
        a,b=raw.get('start_s'),raw.get('end_s')
        number(a,'proposed start',start,end);number(b,'proposed end',a,end)
        if a>=b:raise ValueError('Possession start must precede end')
        for key in ('starts_before_clip','ends_after_clip'):
            if type(raw.get(key)) is not bool:raise ValueError('Clip boundary flags must be boolean')
        text(raw.get('observable_evidence'),'Possession evidence');text(raw.get('team_evidence'),'Selected-team evidence')
        if raw.get('live_status') not in ('live','unknown','replay','interrupted'):raise ValueError('Invalid live/replay status')
        if raw['live_status']=='replay':continue
        for key in ('start_obscured','end_obscured'):
            if type(raw.get(key,False)) is not bool:raise ValueError('Obscured boundary flags must be boolean')
        boundaries=dict(start_known=not (raw['starts_before_clip'] or raw.get('start_obscured',False) or a<=start+.04),
                        end_known=not (raw['ends_after_clip'] or raw.get('end_obscured',False) or b>=end-.04),clip_start_s=start,clip_end_s=end,start_obscured=raw.get('start_obscured',False),end_obscured=raw.get('end_obscured',False))
        partial=not (boundaries['start_known'] and boundaries['end_known'])
        pid=_id(game['id'],'possession',a,round(b,3))
        if pid in seen:raise ValueError('Duplicate event in initial response')
        seen.add(pid)
        row=skeleton('possession',pid,a,b,partial=partial)
        row['dribble_sequence']=raw.get('dribble_sequence',[])
        if not isinstance(row['dribble_sequence'],list):raise ValueError('Expected chronological move list')
        if categories and any(m.get('move') not in categories['dribble_move'] for m in row['dribble_sequence'] if isinstance(m,dict)):
            raise ValueError('Disabled move in sequence')
        items,projected=fields(raw,'possession',row,a,b,partial)
        boundary_flags=['Possession boundary outside clip or obscured; incomplete, inspect wider original context'] if partial else []
        if raw['live_status']!='live':boundary_flags.append('Live/replay status is uncertain; human review required')
        boundaries.update(control_gain_s=a if boundaries['start_known'] else None,
                          control_end_s=b if boundaries['end_known'] else None,
                          starts_before_clip=raw['starts_before_clip'],ends_after_clip=raw['ends_after_clip'],
                          observation=raw['observable_evidence'])
        props=dict(kind='possession',id=pid,record=row,fields=items,evidence=dict(start_s=a,end_s=b,note=raw['observable_evidence'],team_evidence=raw['team_evidence']),
                   flags=boundary_flags,partial=partial,boundaries=boundaries,live_status_suggestion=raw['live_status'],needs_review=True)
        proposals.append(props)
        shots=raw.get('shots')
        if not isinstance(shots,list):raise ValueError('Initial shots must be an array')
        projected_shots=[]
        for shot in shots:
            t=shot.get('video_s');number(t,'proposed release',a,b);text(shot.get('observable_evidence'),'Visible shot-release evidence')
            sid=_id(game['id'],'shot',t)
            if sid in seen:raise ValueError('Duplicate release in initial response')
            seen.add(sid)
            shotrow=skeleton('shot',sid,t,parent=pid)
            for key in ('release_interval','outcome_interval','release_estimated'):
                if shot.get(key) is not None:shotrow[key]=shot[key]
            shotrow['attempt_kind']=shot.get('attempt_kind','field_goal')
            if shotrow['attempt_kind']=='free_throw':shotrow.update(value=1,shot_type='free_throw')
            if shot.get('waved_off') is not None:
                if type(shot['waved_off']) is not bool:raise ValueError('Invalid waved-off flag')
                shotrow['waved_off']=shot['waved_off']
            shotfields,shotprojected=fields(shot,'shot',shotrow,a,b)
            projected_shots.append(shotprojected)
            proposals.append(dict(kind='shot',id=sid,record=shotrow,fields=shotfields,
                evidence=dict(start_s=a,end_s=b,note=shot['observable_evidence']),flags=list(boundary_flags),needs_review=True))
        issues=validate_bundle(game,[projected],projected_shots)
        for candidate in proposals:
            if candidate['id']==pid or candidate['record'].get('possession_id')==pid:
                candidate['flags'] += [i['message'] for i in issues]
    return proposals


def proposals(store,gid):
    return [dict(json.loads(payload),seq=seq,status=status) for seq,payload,status in store.db.execute(
        'SELECT seq,payload,status FROM initial_proposals WHERE game_id=? ORDER BY seq',(gid,))]


def duplicate(kind,row,other):
    if kind=='shot':return abs(row['video_s']-other['video_s'])<=.35
    overlap=max(0,min(row['end_s'],other['end_s'])-max(row['start_s'],other['start_s']))
    return overlap/min(row['end_s']-row['start_s'],other['end_s']-other['start_s'])>=.8


def save_proposals_locked(store,gid,candidates,metadata):
    """Caller owns transaction; overlaps are quarantined, never automatically merged."""
    existing=proposals(store,gid)
    records={k:store.records(gid,k) for k in ('possession','shot')}
    result=dict(created=[],duplicates=[]);skipped_parents=set()
    for item in candidates:
        kind=item['kind'];row=item['record']
        others=records[kind]+[p['record'] for p in existing if p['kind']==kind]
        match=next((r for r in others if r['id']==row['id'] or duplicate(kind,row,r)),None)
        if match or row.get('possession_id') in skipped_parents:
            result['duplicates'].append(dict(id=item['id'],existing_id=match['id'] if match else row['possession_id'],reason='Possible duplicate/overlap: retained existing data, inspect before adding'))
            if kind=='possession':skipped_parents.add(item['id'])
            continue
        payload=dict(item,**metadata)
        store.db.execute('INSERT INTO initial_proposals(game_id,kind,id,payload) VALUES (?,?,?,?)',
            (gid,kind,item['id'],json.dumps(payload,ensure_ascii=False,allow_nan=False)))
        existing.append(payload);result['created'].append(item['id'])
    return result


def decide(store,gid,seq,decision,reviewer,note):
    """Human accepts event existence/bounds only; model fields remain separate/pending."""
    from .review import backup
    if decision not in ('create_draft','reject'):raise ValueError('Unsupported initial proposal decision')
    text(reviewer,'Reviewer');text(note,'Human evidence note')
    saved=backup(store)
    with store.db:
        store.db.execute('BEGIN IMMEDIATE')
        item=next((p for p in proposals(store,gid) if p['seq']==seq),None)
        if not item or item['status']!='pending':raise ValueError('Proposal already reviewed or missing')
        if decision=='create_draft':
            row=dict(item['record']);kind=item['kind']
            if any(duplicate(kind,row,r) or r['id']==row['id'] for r in store.records(gid,kind)):
                raise ValueError('An overlapping annotation already exists; use the correction workflow')
            if kind=='shot' and not any(p['id']==row['possession_id'] for p in store.records(gid,'possession')):
                raise ValueError('Create the parent possession draft first')
            row['annotator']=reviewer;row['notes']=note
            store._save_locked(gid,kind,row,0)
            for field in item['fields']:
                store.add_suggestion(gid,kind,row['id'],field['field_name'],field['suggested_value'],
                    field['evidence_start_s'],field['evidence_end_s'],item['backend_version'],field['observable_evidence'],'AI',
                    dict(field,run_id=item['run_id'],pass_number=1,backend_version=item['backend_version'],
                         analysis_timestamp=item['analysis_timestamp'],evidence_method='video_model'),_commit=False)
        store.db.execute('UPDATE initial_proposals SET status=? WHERE seq=?',(decision,seq))
        event=dict(decision=decision,reviewer=reviewer,note=note,backup=str(saved))
        store.db.execute('INSERT INTO initial_proposal_events(proposal_seq,payload) VALUES (?,?)',(seq,json.dumps(event,ensure_ascii=False)))
    return str(saved)
