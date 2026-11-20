"""Explicit, bounded, one-generation pilots. Preparation never contacts the API."""
import hashlib
import json
import sqlite3
import uuid
from time import monotonic
from datetime import datetime, timezone
from pathlib import Path
from .categories import snapshot
from .definitions import POLICY, POLICY_VERSION
from .inference import validate_response
from .initial import parse_initial, save_proposals_locked
from .review import backup, validate_bundle
from .schema import number, ACTIONS, SHOT_TYPES, DRIBBLE_MOVES, ENDINGS, RESULTS, ZONES, PRESSURES
from .video import review_clip, inspect_video


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _snapshot(store,gid,start,end):
    ps=[p for p in store.records(gid,'possession') if p['start_s']<end and p['end_s']>start and p['status']!='excluded']
    ids={p['id'] for p in ps}
    ss=[s for s in store.records(gid,'shot') if s['possession_id'] in ids and start<=s['video_s']<=end and s['status']!='excluded']
    return ps,ss


def prepare_pilot(store,gid,start,end,model,video_fps=8,max_seconds=60,timeout_s=120,save_as_drafts=False):
    if timeout_s not in (120,300):raise ValueError('Pilot timeout must be 120 or 300 seconds')
    game=store.game(gid);number(start,'Clip start',0,game['duration_s']);number(end,'Clip end',start,game['duration_s'])
    number(end-start,'Pilot duration',.001,max_seconds)
    number(video_fps,'Video sampling FPS',.1,24)
    if not model:raise ValueError('Set a video-capable GEMINI_MODEL before preparing the pilot')
    source=Path(game['video_path']);stat=source.stat()
    clip=review_clip(source,start,end);meta=inspect_video(clip)
    if abs(meta['duration_s']-(end-start))>.1:raise ValueError('Extracted clip duration does not match the requested interval')
    if clip.stat().st_size>14_000_000:raise ValueError('Prepared clip exceeds the Gemini adapter inline limit (14 MB). Shorten the interval.')
    ps,ss=_snapshot(store,gid,start,end)
    mode='initial' if save_as_drafts else ('correction' if store.records(gid,'possession') else 'initial')
    if mode=='correction' and not ps:raise ValueError('No existing possessions overlap this interval. Choose an annotated interval for correction.')
    plan=dict(game_id=gid,mode=mode,save_as_drafts=save_as_drafts,model=model,video_fps=video_fps,request_timeout_ms=int(timeout_s*1000),clip_path=str(clip.resolve()),
        clip_sha256=file_hash(clip),clip_bytes=clip.stat().st_size,start_s=float(start),end_s=float(end),
        source_path=str(source.resolve()),source_stat=dict(size=stat.st_size,mtime_ns=stat.st_mtime_ns),
        possessions=ps,shots=ss,policy_version=POLICY_VERSION,generation_request_limit=1,retries=0)
    plan['categories']=snapshot(store)
    identity={k:plan[k] for k in ('game_id','mode','model','video_fps','clip_sha256','start_s','end_s','policy_version','categories','possessions','shots')}
    plan['request_key']=hashlib.sha256(json.dumps(identity,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    return plan


def pilot_status(store,request_key):
    row=store.db.execute('SELECT status FROM pilot_requests WHERE request_key=?',(request_key,)).fetchone()
    return row[0] if row else None


def reset_failed_pilot(store,request_key):
    # Explicit human action only; prior run logs remain append-only.
    with store.db:
        changed=store.db.execute("UPDATE pilot_requests SET status='ready' WHERE request_key=? AND status='failed'",(request_key,)).rowcount
        if changed!=1:raise ValueError('Only a failed pilot can be explicitly reset')


def run_pilot(store,plan,backend):
    """Call exactly one of backend.propose/analyze; never invoke the two-pass runner."""
    gid=plan['game_id'];game=store.game(gid);start,end=plan['start_s'],plan['end_s']
    categories=snapshot(store)
    if plan.get('categories', categories)!=categories:raise ValueError('Label categories changed. Prepare a fresh preview.')
    if backend.model!=plan['model'] or backend.video_fps!=plan['video_fps']:raise ValueError('Model or sampling changed; prepare and review the pilot again')
    if backend.request_timeout_ms!=plan.get('request_timeout_ms'):raise ValueError('Timeout changed; prepare and review the pilot again')
    if end-start>backend.max_video_seconds:raise ValueError('Pilot exceeds the configured clip limit')
    if not backend.supports_video:raise ValueError('Pilot needs a video-capable backend')
    stat=Path(game['video_path']).stat()
    if dict(size=stat.st_size,mtime_ns=stat.st_mtime_ns)!=plan['source_stat'] or str(Path(game['video_path']).resolve())!=plan['source_path']:
        raise ValueError('Source video changed; prepare the pilot again')
    if file_hash(plan['clip_path'])!=plan['clip_sha256']:raise ValueError('Prepared clip changed; prepare it again')
    ps,ss=_snapshot(store,gid,start,end)
    if ps!=plan['possessions'] or ss!=plan['shots']:raise ValueError('Annotations changed after preview; prepare again')
    if plan['mode']=='initial' and not plan.get('save_as_drafts') and store.records(gid,'possession'):raise ValueError('Match now has annotations; prepare a correction pilot')
    if plan.get('attempt_id') and not any(s['id']==plan['attempt_id'] and s['possession_id']==plan.get('target_id') for s in ss):
        raise ValueError('Selected attempt is outside the previewed interval')
    if pilot_status(store,plan['request_key']) not in (None,'ready'):raise ValueError('This pilot was already submitted or is running. No duplicate request was sent.')
    saved=backup(store)
    run_id=uuid.uuid4().hex;stamp=datetime.now(timezone.utc).isoformat()
    with store.db:
        store.db.execute('BEGIN IMMEDIATE')
        old=pilot_status(store,plan['request_key'])
        if old=='ready':store.db.execute("UPDATE pilot_requests SET status='running',run_id=? WHERE request_key=?",(run_id,plan['request_key']))
        elif old is None:store.db.execute('INSERT INTO pilot_requests(request_key,game_id,run_id,status) VALUES (?,?,?,?)',(plan['request_key'],gid,run_id,'running'))
        else:raise ValueError('Pilot already submitted; no duplicate generation was sent')
    audit=dict(run_id=run_id,workflow='single_request_pilot',mode=plan['mode'],request_key=plan['request_key'],
        analysis_timestamp=stamp,categories=categories,policy_version=POLICY_VERSION,backup=str(saved),requested_model=plan['model'],
        backend_version=backend.version,media={k:plan[k] for k in ('clip_path','clip_sha256','clip_bytes','source_path','start_s','end_s','video_fps')},
        effective_video_fps=backend.video_fps,request_timeout_ms=backend.request_timeout_ms,
        generation_request_limit=1,automatic_retries=0,executed_calls=[],executed_call_details=[],suggestion_ids=[])
    records={(kind,r['id']):r for kind,rows in [('possession',ps),('shot',ss)] for r in rows}
    request=dict(save_valid_drafts=bool(plan.get("save_as_drafts")),policy=POLICY,policy_version=POLICY_VERSION,game_id=gid,team=game['team'],opponent=game['opponent'],roster=game['roster'],
        possessions=ps,shots=ss,pass_number=1,
        field_options=dict(primary_action=ACTIONS,shot_type=SHOT_TYPES,dribble_move=DRIBBLE_MOVES,ending=ENDINGS,result=RESULTS,zone=ZONES,pressure=PRESSURES,player=[*game['roster'],'unknown']),
        media=dict(type='video',path=plan['clip_path'],original_start_s=start,original_end_s=end,timestamp_offset_s=start),
        instruction='One-request pilot only. No second pass. Retain ambiguous labels as unknown and needs_review=true.')
    request['category_definitions']=categories['definitions']
    request['field_options'].update({field:list(values) for field,values in categories['definitions'].items()})
    if plan.get('target_id'):
        pid=plan['target_id']
        request['possessions']=[p for p in ps if p['id']==pid]
        request['shots']=[s for s in ss if s['possession_id']==pid]
        records={(k,r['id']):r for k,rows in [('possession',request['possessions']),('shot',request['shots'])] for r in rows}
        request['instruction']+=' Review this entire possession and its lead-up. Suggest observed control start/end and complete if visible, and explain missing boundaries. Return only requested record IDs.'
    if plan.get('attempt_id'):
        sid=plan['attempt_id']
        request['shots']=[s for s in request['shots'] if s['id']==sid]
        if not request['shots']:raise ValueError('Target release outside supplied footage')
        records={('shot',sid):request['shots'][0]}
        request['shot_context']=True
        audit['attempt_id']=sid
        request['instruction']='Report context_status as keep_looking only when later frames could resolve this release. Use next_control_visible when the next control is seen, broadcast_cut when the broadcast hides the finish, and resolved when the shot is settled. Inspect this single live release. Suggest zone from feet relative to the arc at release, and result independently from flight, rim, rebound or reliable subsequent control. Return shot fields only. Use result evidence times for the outcome. If the rim is off camera or broadcast cuts away, say so.'
    if plan.get('boundary_target'):
        request['boundary_target']=plan['boundary_target']
        request['instruction']+=' Locate the missing or obscured boundary of this existing event in the wider video. Keep it incomplete if not visible.'
    run_started=monotonic()
    try:
        call=dict(operation='propose' if plan['mode']=='initial' else 'analyze',
            sdk_operation='models.generate_content',requested_model=plan['model'],
            original_interval_s=[start,end],effective_video_fps=backend.video_fps,
            request_timeout_ms=backend.request_timeout_ms,started_at=datetime.now(timezone.utc).isoformat(),status='started')
        audit['executed_call_details'].append(call)
        audit['executed_calls'].append(call['operation'])
        call_started=monotonic()
        try:
            response=backend.propose(request) if plan['mode']=='initial' else backend.analyze(request)
        finally:
            call['elapsed_s']=round(monotonic()-call_started,6)
        call['status']='response_received'
        call['finished_at']=datetime.now(timezone.utc).isoformat()
        audit['backend_version']=backend.version
        audit['provider']=getattr(backend,'last_metadata',{})
        audit['returned_response']=response
        if plan['mode']=='initial':
            if plan.get('save_as_drafts'):
                from .drafts import parse_drafts
                candidates,skipped=parse_drafts(response,game,start,end,categories['definitions'])
                skipped.extend(response.get("timestamp_skips",[]))
            else:candidates=parse_initial(response,game,start,end)
        else:
            items=validate_response(response,records,start,end,1,categories['definitions'])
            clipped={p['id'] for p in request['possessions'] if not plan.get('attempt_id') if p['start_s']<start or p['end_s']>end}
            audit['incomplete_possessions']=sorted(clipped)
            for item in items:
                if item['kind']=='possession' and item['record_id'] in clipped:
                    if item['field_name']=='primary_action':item.update(suggested_value='unknown',uncertainty_reason='Full possession crosses pilot clip boundaries; review wider context.')
                    if item['field_name']=='complete':item['suggested_value']=False
            for pid in clipped:
                if not any(s['kind']=='possession' and s['record_id']==pid and s['field_name']=='complete' for s in items):
                    p=records[('possession',pid)]
                    items.append(dict(kind='possession',record_id=pid,field_name='complete',suggested_value=False,
                        evidence_start_s=max(start,p['start_s']),evidence_end_s=min(end,p['end_s']),
                        observable_evidence='Recorded possession boundaries extend outside the submitted clip; full sequence was not supplied.',
                        alternative_label=None,uncertainty_reason='',needs_review=True,derived_from='clip_bounds'))
        with store.db:
            store.db.execute('BEGIN IMMEDIATE')
            current=_snapshot(store,gid,start,end)
            if current!=(ps,ss) or (plan['mode']=='initial' and not plan.get('save_as_drafts') and store.records(gid,'possession')):raise ValueError('Human annotations changed during inference; results were not applied')
            metadata=dict(run_id=run_id,backend_version=backend.version,analysis_timestamp=stamp,clip_path=plan['clip_path'],match_job_id=plan.get('match_job_id'))
            if plan['mode']=='initial':
                if plan.get('save_as_drafts'):
                    from .drafts import save_drafts_locked
                    audit['drafts']=save_drafts_locked(store,gid,candidates,metadata)
                    audit['drafts']['skipped'].extend(skipped)
                else:audit['initial_proposals']=save_proposals_locked(store,gid,candidates,metadata)
                audit['clip_observations']=response['clip_observations']
            else:
                for item in items:
                    seq=store.add_suggestion(gid,item['kind'],item['record_id'],item['field_name'],item['suggested_value'],
                        item['evidence_start_s'],item['evidence_end_s'],backend.version,item['observable_evidence'],'AI',
                        dict(item,**metadata,pass_number=1,evidence_method='video_model'),_commit=False)
                    audit['suggestion_ids'].append(seq)
            if plan.get('attempt_id'):
                shot=records[('shot',plan['attempt_id'])]
                updates={}
                for field in items:
                    name=field['field_name']
                    if name in ('result','zone') and shot.get(name)=='unknown' and field['suggested_value']!='unknown' and not field['uncertainty_reason']:
                        updates[name]=field['suggested_value']
                        if name=='result':updates['outcome_interval']=[field['evidence_start_s'],field['evidence_end_s']]
                if updates and shot.get('ai_generated') and not shot.get('human_edited') and shot['status']=='draft' and shot['revision']==shot.get('ai_saved_revision',1):
                    from .plays import potential_value
                    if 'zone' in updates and shot.get('value') is not None and potential_value(dict(shot,zone=updates['zone']))!=shot['value']:
                        audit['zone_conflict']='Suggested release location conflicts with stored attempt value; kept as a suggestion.'
                        updates.pop('zone')
                    if updates:store._save_locked(gid,'shot',dict(shot,**updates,ai_saved_revision=shot['revision']+1),shot['revision'])
            store.db.execute("UPDATE pilot_requests SET status='completed' WHERE request_key=?",(plan['request_key'],))
        audit['status']='completed'
        return audit
    except Exception as exc:
        # Only known, sanitized adapter / local-validation errors may reach the UI.
        audit['status']='failed';audit['suggestion_ids']=[]
        audit['failure_stage']='local_validation_or_storage' if 'returned_response' in audit else 'backend_request_or_response'
        if call['status']!='response_received':
            call['status']='failed'
            call['finished_at']=datetime.now(timezone.utc).isoformat()
        diagnostics=getattr(exc,'diagnostics',{})
        if diagnostics:
            audit['error_diagnostics']=diagnostics
            call['error_diagnostics']=diagnostics
        audit['error']=str(exc) if isinstance(exc,ValueError) else 'Pilot failed unexpectedly; no automatic retry was sent.'
        with store.db:store.db.execute("UPDATE pilot_requests SET status='failed' WHERE request_key=?",(plan['request_key'],))
        raise ValueError(audit['error']) from None
    finally:
        audit['elapsed_s']=round(monotonic()-run_started,6)
        audit['provider']=getattr(backend,'last_metadata',{})
        with store.db:store.db.execute('INSERT INTO analysis_runs(game_id,payload) VALUES (?,?)',(gid,json.dumps(audit,ensure_ascii=False,allow_nan=False)))
