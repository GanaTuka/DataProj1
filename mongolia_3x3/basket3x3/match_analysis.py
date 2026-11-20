"""Sequential, manually started video batches with durable per-clip checkpoints."""
import hashlib
import json
from pathlib import Path
from .schema import number,validate_record
from .video import inspect_video
from .pilot import prepare_pilot,run_pilot,pilot_status,reset_failed_pilot
from .review import backup
from .definitions import POLICY_VERSION


def intervals(duration,clip_seconds=20,overlap_seconds=5):
    number(duration,'Video duration',.001)
    number(clip_seconds,'Clip seconds',1,120)
    number(overlap_seconds,'Overlap seconds',.1,clip_seconds-.1)
    result=[];start=0.
    while start<duration:
        end=min(duration,start+clip_seconds)
        result.append([round(start,6),round(end,6)])
        if end>=duration:break
        start+=clip_seconds-overlap_seconds
    return result


def prepare_match(store,gid,model,fps=8,timeout_s=120,clip_seconds=20,overlap_seconds=5,extra_limit=2,resume_job_id=None):
    if not model:raise ValueError('Configure a Gemini model')
    number(fps,'Video sampling FPS',.1,24)
    if timeout_s not in (120,300):raise ValueError('Timeout must be 120 or 300 seconds')
    if type(extra_limit) is not int or not 0<=extra_limit<=5:raise ValueError('Boundary request cap must be 0–5')
    # Numeric spelling must not create a new job (4 and 4.0 are the same FPS).
    fps=float(fps);clip_seconds=float(clip_seconds);overlap_seconds=float(overlap_seconds)
    game=store.game(gid);source=Path(game['video_path']).resolve();stat=source.stat()
    meta=inspect_video(source)
    plan=dict(game_id=gid,model=model,fps=fps,timeout_s=timeout_s,clip_seconds=clip_seconds,overlap_seconds=overlap_seconds,
        extra_limit=extra_limit,duration_s=meta['duration_s'],source=str(source),source_size=stat.st_size,source_mtime_ns=stat.st_mtime_ns,
        team=game['team'],opponent=game['opponent'],roster=game['roster'],policy_version=POLICY_VERSION,workflow_version=1)
    # Transport timeout and boundary budget may change on manual resume without replaying completed clips.
    identity={k:v for k,v in plan.items() if k not in ('timeout_s','extra_limit')}
    plan['id']=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()
    plan['intervals']=intervals(meta['duration_s'],clip_seconds,overlap_seconds)
    if resume_job_id is not None:
        job=get_job(store,resume_job_id)
        if not job or any(job['plan'][k]!=v for k,v in plan.items() if k not in ('id','model','timeout_s','extra_limit','intervals')):
            raise ValueError('Settings or source differ from the saved job. Restore saved analysis settings before resuming.')
        plan['id']=resume_job_id
    return plan


def get_job(store,job_id):
    row=store.db.execute('SELECT payload FROM match_analysis_jobs WHERE id=?',(job_id,)).fetchone()
    return json.loads(row[0]) if row else None


def checkpoint(store,job):
    with store.db:
        store.db.execute('UPDATE match_analysis_jobs SET payload=? WHERE id=?',(json.dumps(job,allow_nan=False),job['id']))


def unresolved(store,job_id,gid):
    return [p for p in store.records(gid,'possession') if p.get('ai_match_job_id')==job_id and p['status']=='draft'
            and p.get('ai_boundaries') and not all(p['ai_boundaries'][k] for k in ('start_known','end_known'))]


def boundary_interval(row,duration,max_seconds):
    start=max(0.,row['start_s']-10);end=min(duration,row['end_s']+10)
    if end-start>max_seconds:
        if not row['ai_boundaries']['start_known']:end=min(duration,start+max_seconds)
        else:start=max(0.,end-max_seconds)
    return [start,end]


def failure_diagnostics(store,job,task):
    if task.get('error_diagnostics'):return task['error_diagnostics']
    for audit in reversed(store.audit_rows('analysis_runs',job['game_id'])):
        if audit.get('request_key')==task.get('request_key'):
            return audit.get('error_diagnostics',{})
    return {}


def retry_preview(store,job,index):
    parent=job['clips'][index]
    if parent['status']!='failed':raise ValueError('Select a failed clip')
    if parent.get('retry_clips'):
        return [t['interval'] for t in parent['retry_clips'] if t['status']!='completed']
    diagnostics=[failure_diagnostics(store,job,parent)]
    diagnostics.extend(a.get('error_diagnostics',{}) for a in store.audit_rows('analysis_runs',job['game_id'])
                       if a.get('request_key')==parent.get('request_key'))
    a,b=parent['interval']
    # This is a manual retry preview, not an automatic response to a 503.
    if any(d.get('http_status')==504 or d.get('exception_type')=='ReadTimeout' for d in diagnostics):
        return [[round(a+x,6),round(a+y,6)] for x,y in intervals(b-a,8,2)]
    return [parent['interval']]


def remaining_gaps(job):
    return [dict(interval=t['interval'],status=t['status'],error=t.get('error'))
            for parent in job['clips'] for t in parent.get('retry_clips',[parent]) if t['status']!='completed']


def attempt_clip(store,job,task,backend):
    try:_run_clip(store,job,task,backend)
    except Exception:
        diagnostic=task.get('error_diagnostics',{})
        if diagnostic.get('stage')=='draft_timestamp_validation':return
        if diagnostic.get('http_status') not in (503,504) and diagnostic.get('exception_type')!='ReadTimeout':raise
        # Persist transient failures as gaps; later clips are independent requests, not retries.


def run_match(store,plan,backend,first_clips=None,on_progress=None,retry_index=None,test_index=None,extension_index=None):
    """Continue past transient failures; failed clips require an explicit retry action."""
    if first_clips is not None and (type(first_clips) is not int or first_clips<1):raise ValueError('Invalid test clip count')
    if (backend.model,backend.video_fps,backend.request_timeout_ms)!=(plan['model'],plan['fps'],plan['timeout_s']*1000):
        raise ValueError('Model, FPS or timeout changed; review the match preview')
    if plan['clip_seconds']>backend.max_video_seconds:raise ValueError('Clip length exceeds the configured backend limit')
    stat=Path(plan['source']).stat();game=store.game(plan['game_id'])
    if (stat.st_size,stat.st_mtime_ns)!=(plan['source_size'],plan['source_mtime_ns']) or str(Path(game['video_path']).resolve())!=plan['source']:
        raise ValueError('Source video changed; prepare a new match preview')
    if any(game[k]!=plan[k] for k in ('team','opponent','roster')):raise ValueError('Match team or roster changed; prepare again')
    # Duration comes from the original video, not manually entered clip bounds.
    updated=dict(game,duration_s=plan['duration_s'])
    for kind in ('possession','shot'):
        for row in store.records(game['id'],kind):validate_record(kind,row,updated)
    existing=get_job(store,plan['id'])
    if existing and any(existing['plan'][k]!=v for k,v in plan.items() if k not in ('id','model','timeout_s','extra_limit','intervals')):
        raise ValueError('Only the model, timeout and boundary budget may change within a saved job')
    if existing and existing['status']=='running':raise ValueError('This match analysis is already running; no duplicate requests sent')
    if retry_index is not None:
        if not existing or type(retry_index) is not int or not 0<=retry_index<len(existing['clips']):raise ValueError('Invalid failed clip')
        retry_preview(store,existing,retry_index)
    if test_index is not None:
        if retry_index is not None or first_clips is not None or not existing or type(test_index) is not int or not 0<=test_index<len(existing['clips']):raise ValueError('Invalid one-clip test selection')
        selected=existing['clips'][test_index]
        if selected['status'] not in ('pending','failed') or selected.get('retry_clips'):raise ValueError('Select an unfinished unsplit clip; use Resume retry for existing shorter clips')
    if extension_index is not None:
        if not existing or not 0<=extension_index<len(existing['extras']) or existing['extras'][extension_index]['status']!='failed':
            raise ValueError('Select a failed boundary request')
    saved=backup(store)
    with store.db:
        store.db.execute('BEGIN IMMEDIATE')
        job=get_job(store,plan['id'])
        if job and job['status']=='running':raise ValueError('This match analysis is already running')
        if not job:
            job=dict(id=plan['id'],game_id=plan['game_id'],plan=plan,status='ready',extra_attempts=0,backup=str(saved),
                clips=[dict(interval=bounds,status='pending',attempts=0,kind='initial') for bounds in plan['intervals']],extras=[])
            store.db.execute('INSERT INTO match_analysis_jobs VALUES (?,?,?)',(job['id'],game['id'],json.dumps(job)))
        if job['plan']['model']!=plan['model']:
            job.setdefault('model_changes',[]).append(dict(previous=job['plan']['model'],selected=plan['model'],completed_clips=sum(t['status']=='completed' for t in job['clips'])))
        job['next_model']=plan['model']
        job['plan']=plan
        job['status']='running';job.pop('error',None)
        store.db.execute('UPDATE match_analysis_jobs SET payload=? WHERE id=?',(json.dumps(job),job['id']))
        store.db.execute('UPDATE games SET payload=? WHERE id=?',(json.dumps(updated),game['id']))
    try:
        if extension_index is not None:
            targets=[job['extras'][extension_index]]
        elif retry_index is not None:
            parent=job['clips'][retry_index]
            bounds=retry_preview(store,job,retry_index)
            if not parent.get('retry_clips') and bounds!=[parent['interval']]:
                parent['original_error']=parent.get('error')
                parent['retry_clips']=[dict(interval=x,status='pending',attempts=0,kind='retry') for x in bounds]
                checkpoint(store,job)
            targets=[t for t in parent.get('retry_clips',[parent]) if t['status']!='completed']
        elif test_index is not None:
            targets=[job['clips'][test_index]]
        else:
            targets=[t for t in (job['clips'][:first_clips] if first_clips is not None else job['clips'])
                     if t['status'] not in ('completed','failed')]
        for task in targets:
            attempt_clip(store,job,task,backend)
            if retry_index is not None and parent.get('retry_clips'):
                parent['status']='completed' if all(t['status']=='completed' for t in parent['retry_clips']) else 'failed'
                if parent['status']=='completed':parent.pop('error',None)
                checkpoint(store,job)
            if on_progress:on_progress(job)
        if first_clips is None and retry_index is None and test_index is None and extension_index is None:
            # Only after the neighboring initial clips have had a chance to recover bounds.
            checked={t.get('record_id') for t in job['extras']}
            for task in job['extras']:
                if task['status'] not in ('completed','failed') and job['extra_attempts']<plan['extra_limit']:
                    attempt_clip(store,job,task,backend)
                    checked.add(task['record_id'])
                    if on_progress:on_progress(job)
            for row in unresolved(store,job['id'],game['id']):
                if job['extra_attempts']>=plan['extra_limit']:break
                if row['id'] in checked or row.get('ai_saved_revision')!=row['revision']:continue
                bounds=boundary_interval(row,plan['duration_s'],backend.max_video_seconds)
                if any(t['interval']==bounds and t['status']=='completed' for t in job['clips']+job['extras']):
                    job.setdefault('boundary_skipped',[]).append(dict(id=row['id'],reason='No wider unprocessed source interval available; edit incomplete draft'))
                    continue
                task=dict(interval=bounds,status='pending',attempts=0,kind='boundary',record_id=row['id'])
                job['extras'].append(task);checkpoint(store,job)
                attempt_clip(store,job,task,backend)
                if on_progress:on_progress(job)
        job['status']='completed' if all(t['status']=='completed' for t in job['clips']) and first_clips is None else 'paused'
        if any(t['status']=='failed' for t in job['clips']+job['extras']):job['status']='gaps'
    except Exception as exc:
        job['status']='quota_paused' if locals().get('task',{}).get('error_diagnostics',{}).get('http_status')==429 else 'failed'
        job['error']=str(exc) if isinstance(exc,(ValueError,OSError)) else 'Unexpected local failure; progress retained. No automatic retry.'
    finally:
        job['remaining_gaps']=remaining_gaps(job)
        job['unresolved_boundaries']=[p['id'] for p in unresolved(store,job['id'],game['id'])]
        checkpoint(store,job)
    return job


def _run_clip(store,job,task,backend):
    plan=job['plan'];a,b=task['interval']
    key=hashlib.sha256(f"match:{job['id']}:{task['kind']}:{a}:{b}:{task.get('record_id','')}".encode()).hexdigest()
    task['request_key']=key
    # Recover a committed response after interruption without generating it again.
    status=pilot_status(store,key)
    if status=='completed':
        audits=[r for r in store.audit_rows('analysis_runs',job['game_id']) if r.get('request_key')==key]
        task.update(status='completed',audit_run_id=audits[-1]['run_id'] if audits else None,
                    drafts=audits[-1].get('drafts',{}) if audits else {},note='Recovered committed clip; no repeat request')
        checkpoint(store,job);return
    if status=='running':raise ValueError('Clip request is still marked running; inspect its audit before resubmitting')
    task['status']='preparing';task.pop('error_diagnostics',None);checkpoint(store,job)
    try:
        clip=prepare_pilot(store,job['game_id'],a,b,plan['model'],plan['fps'],backend.max_video_seconds,
                           timeout_s=plan['timeout_s'],save_as_drafts=True)
        clip.update(request_key=key,match_job_id=job['id'])
        if task['kind']=='boundary':
            clip['boundary_target']=next((r for r in store.records(job['game_id'],'possession') if r['id']==task['record_id']),None)
        if status=='failed':reset_failed_pilot(store,key)  # This invocation is an explicit manual resume.
        task['attempts']+=1;task['status']='running';task['requested_model']=backend.model
        if task['kind']=='boundary':
            job['extra_attempts']+=1
        task.update(category_version=clip['categories']['version'],effective_video_fps=plan['fps'],request_timeout_ms=plan['timeout_s']*1000)
        checkpoint(store,job)
        audit=run_pilot(store,clip,backend)
        task.update(status='completed',audit_run_id=audit['run_id'],drafts=audit.get('drafts',{}),backend_version=audit['backend_version'])
        task.pop('error',None);task.pop('error_diagnostics',None)
    except Exception as exc:
        task['status']='failed'
        task['error_diagnostics']=failure_diagnostics(store,job,task)
        task['error']=str(exc) if isinstance(exc,(ValueError,OSError)) else 'Unexpected local failure'
        raise
    finally:checkpoint(store,job)
