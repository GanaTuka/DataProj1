"""A single resumable, source-only match analysis runner."""
import json
import math
import os
import shutil
import subprocess
import time
import uuid
from pathlib import Path
import cv2
from filelock import FileLock

from .generation import identity,records
from .video import file_hash
from .vision_provider import frames,model_info,observe
from .scenes import scan_window
from .scoreboard import scoring_candidates,read_fields,POLAND_LAYOUT


def start(db,gid,interval=None,model='qwen3-vl:2b-instruct',budget=3,new=False):
    row=db.execute('select metadata from matches where id=?',(gid,)).fetchone()
    if not row:raise ValueError('Unknown match')
    game=json.loads(row[0]);path=Path(game['video_path'])
    from .frame_manifest import probe
    stream=probe(path);duration=float(stream['duration'])
    a,b=map(float,interval or (0,duration))
    if not 0<=a<b<=duration or type(budget)!=int or not 0<=budget<=3:raise ValueError('Invalid interval or retry budget (0–3)')
    cfg=dict(version='autonomous_v2_1.0',visual_protocol=5,source_sha256=file_hash(path),stream=stream,interval=[a,b],model=model,
             budget=budget,registration=game,global_fps=2,detector_period_s=2,scoreboard_period_s=2,
             detector_sha256=file_hash('yolo11n.pt') if Path('yolo11n.pt').is_file() else None,
             layout=game.get('scoreboard_layout',POLAND_LAYOUT if gid=='MGL_VS_POL_WOMEN_2025_SEMIFINAL' else {}))
    encoded=json.dumps(cfg,sort_keys=True)
    prior=db.execute('select id from runs where match_id=? and config=? order by rowid desc limit 1',(gid,encoded)).fetchone()
    if prior and not new:return prior[0]
    key=uuid.uuid4().hex
    with db:db.execute("insert into runs(id,match_id,config,status) values(?,?,?,'ready')",(key,gid,encoded))
    return key


def checkpoint(db,run,stage,unit,fn):
    key=str(unit)
    row=db.execute('select payload from evidence where run=? and stage=? and unit=?',(run,stage,key)).fetchone()
    if row:return json.loads(row[0])
    state=db.execute('select status from runs where id=?',(run,)).fetchone()[0]
    if state in ('paused','cancelled'):raise InterruptedError(state)
    if stage in ('scenes','scoreboard','objects'):
        current=db.execute('select match_id,config from runs where id=?',(run,)).fetchone()
        cfg=json.loads(current['config'])
        for old in db.execute("""select e.run,e.payload,r.config from evidence e join runs r on r.id=e.run
            where r.match_id=? and e.stage=? and e.unit=? order by e.rowid desc""",(current['match_id'],stage,key)):
            old_cfg=json.loads(old['config'])
            relevant=['source_sha256','interval','global_fps','version']
            if stage=='objects':
                relevant+=['detector_sha256','detector_period_s']
                if cfg['registration'].get('kit_colors') != old_cfg['registration'].get('kit_colors'):
                    continue
            if stage=='scoreboard':relevant+=['layout','scoreboard_period_s']
            if all(cfg.get(k)==old_cfg.get(k) for k in relevant):
                data=json.loads(old['payload']);data['reused_from_generation']=old['run']
                with db:db.execute('insert into evidence values(?,?,?,?,?)',(run,stage,key,json.dumps(data),0))
                return data
    t=time.monotonic()
    try:data=fn()
    except InterruptedError:raise
    except Exception as exc:
        with db:db.execute('insert into failures(run,stage,unit,error,elapsed) values(?,?,?,?,?)',
                           (run,stage,key,str(exc),time.monotonic()-t))
        raise
    with db:db.execute('insert into evidence values(?,?,?,?,?)',(run,stage,key,json.dumps(data,allow_nan=False),time.monotonic()-t))
    return data


def chunks(a,b,size):
    while a<b:
        end=min(a+size,b)
        if b-end<.5:end=b  # fold a sub-0.5 s tail into this chunk: it may hold no decodable frame
        yield a,end
        a=end


def decide(primary,review,objects):
    """One-to-one correspondence. Require an independent detector cue for release presence."""
    remaining=list(review)
    decisions=[]
    seen=set()
    for item in primary:
        signature=identity(item)
        if signature in seen:
            decisions.append(dict(candidate=item,review=None,status='rejected',reason='Identical observation of the same decoded frame'))
            continue
        seen.add(signature)
        matches=[v for v in remaining if v['kind']==item['kind'] and abs(v['time_s']-item['time_s'])<=.8
                 and (item['team']==v['team'] or 'unknown' in (item['team'],v['team']))]
        other=matches[0] if len(matches)==1 else None
        if other:remaining.remove(other)
        status='unresolved'
        reason='Missing or ambiguous blind-pass correspondence'
        if item['live']=='replay' and other and other['live']=='replay':
            status,reason='excluded','Both passes observed replay'
        elif other and item['live']==other['live']=='live':
            reason='No independent evidence of ball release and control'
            # A generic sports-ball detection cannot establish a shot, let alone its outcome.
        decisions.append(dict(candidate=item,review=other,status=status,reason=reason,
                              nearby_ball_detections=sum(s['class']=='sports ball' and abs(s['time_s']-item['time_s'])<=.8 for s in objects)))
    decisions.extend(dict(candidate=None,review=v,status='unresolved',reason='Blind reviewer alone proposed this event') for v in remaining)
    return decisions


def run_analysis(db,run,stop_after=None):
    row=db.execute('select * from runs where id=?',(run,)).fetchone()
    if not row:raise ValueError('Unknown generation')
    cfg=json.loads(row['config']);game=cfg['registration'];path=game['video_path'];a,b=cfg['interval']
    dbfile=db.execute('pragma database_list').fetchone()[2]
    with FileLock(dbfile+'.'+run+'.lock',timeout=0):
        if row['status']=='cancelled':raise ValueError('Cancelled generation; start a new generation')
        if row['status']=='complete':return
        with db:db.execute("update runs set status='running',issue=null where id=?",(run,))
        cap=None
        try:
            if file_hash(path)!=cfg['source_sha256']:raise ValueError('Original video fingerprint changed')
            cap=cv2.VideoCapture(path,cv2.CAP_FFMPEG,[cv2.CAP_PROP_N_THREADS,2])
            if not cap.isOpened():raise ValueError('Cannot decode original video')
            boundaries=[a,b]
            for x,y in chunks(a,b,60):
                d=checkpoint(db,run,'scenes',x,lambda:dict(interval=[x,y],**scan_window(path,x,y,2,12)))
                boundaries.extend(c['time_s'] for c in d['cuts'] if a<c['time_s']<b)
            if stop_after=='scenes':return
            from .tracking import Detector
            detector=Detector(cfg['detector_sha256'])
            edges=sorted(set(boundaries))
            # Every view including unknown/replay candidates remains eligible for visual inspection.
            for x,y in zip(edges,edges[1:]):
                checkpoint(db,run,'objects',x,lambda:detector.segment(cap,x,y,game))
            if stop_after=='objects':return
            if cfg['layout'] and shutil.which('tesseract'):
                for x,y in chunks(a,b,60):
                    def ocr():
                        return dict(interval=[x,y],samples=[dict(video_s=m['time_s'],frame_index=m['frame_index'],fields=read_fields(img,cfg['layout']))
                            for m,img in frames(cap,x,y,max(1,math.ceil((y-x)/2)))])
                    checkpoint(db,run,'scoreboard',x,ocr)
            if stop_after=='scoreboard':return
            engine=model_info(cfg['model'])
            pin=checkpoint(db,run,'provider','digest',lambda:engine)
            if pin['digest']!=engine['digest']:raise ValueError('Model digest changed; create a new generation')
            all_objects=[o for r in records(db,run,'objects') for o in r['objects']]
            for left,right in zip(edges,edges[1:]):
                for x,y in chunks(left,right,8):
                    def observation(role,lo=x,hi=y,count=9,phase=.25):
                        obs=observe(cfg['model'],game,frames(cap,lo,hi,count,phase),role,protocol=cfg.get('visual_protocol',4))
                        return dict(obs,interval=[lo,hi],digest=engine['digest'])
                    checkpoint(db,run,'primary',x,lambda:observation('initial observations'))
                    checkpoint(db,run,'reviewer',x,lambda:observation('independent search for visible events',phase=.75))
            # Complete both observation passes before spending time on disputed events.
            for left,right in zip(edges,edges[1:]):
                for x,y in chunks(left,right,8):
                    saved = dict(db.execute(
                        "select stage,payload from evidence where run=? and unit=? and stage in ('primary','reviewer')",
                        (run,str(x))))
                    primary=json.loads(saved['primary'])
                    blind=json.loads(saved['reviewer'])
                    def adjudicate():
                        decisions=decide(primary.get('events',[]),blind.get('events',[]),all_objects)
                        issues=[r['error'] for r in (primary,blind) if 'error' in r]
                        targets=[(str(i),(r['candidate'] or r['review'])['time_s']) for i,r in enumerate(decisions) if r['status']=='unresolved']
                        if issues:targets.append(('invalid',(x+y)/2))
                        for key,t in targets:
                            for n in range(cfg['budget']):
                                lo=max(a,t-1-n*.5);hi=min(b,t+1+n*.5)
                                if cfg.get('visual_protocol',4)>=5 and key!='invalid':
                                    event=decisions[int(key)]['candidate'] or decisions[int(key)]['review']
                                    if event['kind'] in ('release','free_throw_release'):
                                        lo=max(a,t-3-n);hi=min(b,t+6+n)
                                if lo>=hi:continue
                                unit=f'{x}/{key}/{n}'
                                def focused():
                                    nearby=frames(cap,lo,hi,6)
                                    center_a=max(lo,t-.45);center_b=min(hi,t+.45)
                                    nearby+=frames(cap,center_a,center_b,12,.5)
                                    ordered={f['frame_index']:(f,img) for f,img in nearby}
                                    if len(ordered)<2:raise ValueError('Insufficient distinct frames for motion reanalysis')
                                    packet=[ordered[k] for k in sorted(ordered)]
                                    response=observe(cfg['model'],game,packet,'verify release, outcome and live status',protocol=cfg.get('visual_protocol',4))
                                    return dict(response,interval=[lo,hi],digest=engine['digest'],disputed_time_s=t)
                                targeted=checkpoint(db,run,'targeted',unit,focused)
                                if key!='invalid':
                                    decisions[int(key)].setdefault('reanalysis',[]).append(unit)
                                else:
                                    for event in targeted.get('events',[]):
                                        already_seen=any((d['candidate'] or d['review'])['kind']==event['kind']
                                            and (d['candidate'] or d['review'])['frame_index']==event['frame_index']
                                            for d in decisions)
                                        if not already_seen:
                                            decisions.append(dict(candidate=None,review=event,status='unresolved',
                                                reason='Targeted inspection alone proposed this event',reanalysis=[unit]))
                                    if targeted.get('events') and 'error' not in targeted:break
                                if 'error' not in targeted and not targeted['events']:break
                        return dict(interval=[x,y],decisions=decisions,issues=issues)
                    checkpoint(db,run,'decisions',x,adjudicate)
            freeze(db,run,cfg)
            errors=[e for d in records(db,run,'decisions') for e in d['issues']]
            missing=[] if records(db,run,'scoreboard') else ['Scoreboard layout or OCR engine unavailable']
            with db:db.execute('update runs set status=?,issue=? where id=?',('partial' if errors or missing else 'complete','; '.join((errors+missing)[:3]),run))
        except InterruptedError:return
        except Exception as exc:
            with db:db.execute("update runs set status='blocked',issue=? where id=?",(str(exc),run))
            raise
        finally:
            if cap:cap.release()
            with db:db.execute("update runs set status='paused' where id=? and status='running'",(run,))


def freeze(db,run,cfg):
    from .offline_events import reconstruct
    observations=[]
    from .verification import resolve
    blocks=records(db,run,'decisions')
    targets={r[0]:json.loads(r[1]) for r in db.execute("select unit,payload from evidence where run=? and stage='targeted'",(run,))}
    reviewed,changes=resolve(blocks,records(db,run,'scoreboard'),targets,cfg['registration'])
    for decision in reviewed:
        event = decision['candidate'] or decision['review']
        decision['event_id'] = identity([run, decision['source_interval'], event])
        decision['reviewer_model'] = cfg['model']
    checkpoint(db,run,'verified','fields',lambda:dict(events=reviewed,score_changes=changes))
    for block in blocks:
        for decision in block['decisions']:
            v=decision['candidate'] or decision['review']
            if decision['status'] in ('excluded','rejected') or v['live']!='live':continue
            rid=identity([run,block['interval'],v])
            team=cfg['registration'].get(v['team'],'unknown') if v['team'] in ('team','opponent') else 'unknown'
            if v['kind']=='gain_control' and team=='unknown':continue
            observations.append(dict(id=rid,kind=v['kind'],time_s=v['time_s'],team=team,attempt_id=rid,note=v['note']))
            if v['outcome_s'] and v['kind'] in ('release','free_throw_release'):
                observations.append(dict(id=rid+'-out',kind='outcome',time_s=v['outcome_s'],attempt_id=rid,result=v['outcome'],note=v['note']))
    for d in records(db,run,'scenes'):
        observations.extend(dict(id='cut-'+str(c['time_s']),kind='cut',time_s=c['time_s'],note='Candidate camera transition') for c in d['cuts'])
    game=cfg['registration']
    return checkpoint(db,run,'frozen','baseline',lambda:dict(status='candidate',**reconstruct(observations,game['team'],game['opponent'],float(cfg['stream']['duration']))))
