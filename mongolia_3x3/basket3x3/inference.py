"""Pluggable temporal inference. No model ships here and no labels are fabricated.

BASKET3X3_BACKEND=your_adapter:create_backend. A backend receives local clip/frame
paths and is responsible for encoding them for its actual video-capable model.
"""
import importlib
import json
import math
import os
import uuid
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from .definitions import POLICY, POLICY_VERSION
from .schema import primary_action, number, ACTIONS, DRIBBLE_MOVES, SHOT_TYPES, ENDINGS, RESULTS, ZONES, PRESSURES
from .review import FIELDS, ENUMS, NUMBERS, blank, validate_bundle
from .video import inspect_video, review_bounds, review_clip


@dataclass(frozen=True)
class Sampling:
    context_s: float = 3.
    coarse_fps: float = 1.
    dense_fps: float = 12.
    dense_radius_s: float = .75
    max_frames: int = 192

    def validate(self):
        for name,value in asdict(self).items():number(value,name,0 if name=='context_s' else .001)
        if type(self.max_frames) is not int:raise ValueError('max_frames must be an integer')
        if self.dense_fps<self.coarse_fps:raise ValueError('Dense rate must be at least coarse rate')


def load_backend():
    from .config import load_local_environment
    load_local_environment()
    spec=os.environ.get('BASKET3X3_BACKEND','').strip()
    if not spec:raise ValueError('No inference backend configured. Set BASKET3X3_BACKEND=module:create_backend; no AI video analysis has run.')
    module,sep,factory=spec.partition(':')
    if not sep:raise ValueError('Use module:factory for BASKET3X3_BACKEND')
    backend=getattr(importlib.import_module(module),factory)()
    if not isinstance(getattr(backend,'version',None),str) or not backend.version.strip():raise ValueError('Backend must declare its model/backend version')
    if type(getattr(backend,'supports_video',None)) is not bool:raise ValueError('Backend must declare supports_video')
    if not callable(getattr(backend,'analyze',None)):raise ValueError('Backend must implement analyze(request)')
    if not backend.supports_video and not callable(getattr(backend,'locate',None)):raise ValueError('Frame backend must implement locate(request) for coarse event localization')
    return backend


def sampling_times(start,end,settings,events=(),limit=None):
    settings.validate()
    number(start,'start',0);number(end,'end',start)
    if end<=start:raise ValueError('Empty sampling interval')
    cap=min(settings.max_frames,limit or settings.max_frames)
    times=set()
    def interval(a,b,rate):
        count=math.ceil((b-a)*rate)+1
        if count>cap:raise ValueError('Frame limit exceeded; adjust sampling or use a video backend. No frames silently dropped.')
        times.update(round(min(b,a+i/rate),6) for i in range(count))
    interval(start,end,settings.coarse_fps)
    for event in events:
        number(event,'event timestamp',start,end)
        interval(max(start,event-settings.dense_radius_s),min(end,event+settings.dense_radius_s),settings.dense_fps)
    if len(times)>cap:raise ValueError('Combined frame limit exceeded; adjust sampling or use a video backend')
    return sorted(times)


def frame_packet(path,start,end,settings,events=(),limit=None,out=None):
    """Execute timestamped frame extraction; not a semantic annotation model."""
    import cv2
    times=sampling_times(start,end,settings,events,limit)
    meta=inspect_video(path)
    out=Path(out or Path('outputs/analysis_media')/uuid.uuid4().hex);out.mkdir(parents=True,exist_ok=True)
    cap=cv2.VideoCapture(str(path));frames=[];hints=[];previous=None
    try:
        for t in times:
            idx=min(meta['frames']-1,int(round(t*meta['fps'])))
            if frames and idx==frames[-1]['frame_index']:continue
            cap.set(cv2.CAP_PROP_POS_FRAMES,idx);ok,img=cap.read()
            if not ok:raise ValueError(f'Cannot decode frame at {t}')
            if img.shape[1]>960:img=cv2.resize(img,(960,round(img.shape[0]*960/img.shape[1])))
            dest=out/f'{idx:09d}.jpg'
            if not cv2.imwrite(str(dest),img):raise ValueError('Cannot write extracted frame')
            hist=cv2.calcHist([cv2.cvtColor(img,cv2.COLOR_BGR2HSV)],[0,1],None,[24,16],[0,180,0,256])
            cv2.normalize(hist,hist)
            stamp=idx/meta['fps']
            if previous is not None and cv2.compareHist(previous,hist,cv2.HISTCMP_BHATTACHARYYA)>.65:
                hints.append(dict(start_s=frames[-1]['timestamp_s'],end_s=stamp,reason='Possible visual cut; heuristic only, not replay classification'))
            previous=hist
            frames.append(dict(timestamp_s=stamp,frame_index=idx,path=str(dest.resolve())))
    finally:cap.release()
    packet=dict(type='frames',source_path=str(Path(path).resolve()),start_s=start,end_s=end,frames=frames,
                sampling=asdict(settings),cut_hints=hints,semantic_inference=False)
    (out/'manifest.json').write_text(json.dumps(packet,indent=2),encoding='utf-8')
    return packet


def _records(store,gid,pid):
    parent=next((p for p in store.records(gid,'possession') if p['id']==pid),None)
    if parent is None:raise ValueError('Select an existing possession; first mark evidence-backed boundaries for a new match')
    return parent,[s for s in store.records(gid,'shot') if s['possession_id']==pid]


def validate_response(response,records,start,end,pass_number,categories=None):
    """Reject malformed/unlinked evidence, require explicit uncertainty and alternatives."""
    if not isinstance(response,dict) or not isinstance(response.get('suggestions'),list):raise ValueError('Backend must return an object containing suggestions[]')
    result=[];seen=set()
    required={'kind','record_id','field_name','suggested_value','evidence_start_s','evidence_end_s',
              'observable_evidence','alternative_label','uncertainty_reason','needs_review'}
    for raw in response['suggestions']:
        if not isinstance(raw,dict) or not required<=raw.keys():raise ValueError('Incomplete backend suggestion')
        item=dict(raw);key=(item['kind'],item['record_id'],item['field_name'])
        if key in seen:raise ValueError('Duplicate field in backend response')
        seen.add(key)
        row=records.get(key[:2])
        if row is None or key[2] not in FIELDS.get(key[0],()):raise ValueError('Unknown record or field in backend response')
        number(item['evidence_start_s'],'evidence_start_s',start,end)
        number(item['evidence_end_s'],'evidence_end_s',item['evidence_start_s'],end)
        if item['evidence_start_s']>=item['evidence_end_s']:raise ValueError('Evidence interval must have duration')
        if not isinstance(item['observable_evidence'],str) or not item['observable_evidence'].strip():raise ValueError('Observable evidence is required, including missing motion')
        if not isinstance(item['uncertainty_reason'],str):raise ValueError('uncertainty_reason must be text')
        if item['needs_review'] is not True:raise ValueError('All AI proposals must need human review')
        item['candidate_label']=item['suggested_value']
        if categories and key[2] in categories and not isinstance(item['suggested_value'],str):raise ValueError('Invalid suggested label')
        if categories and key[2] in categories and item['suggested_value'] not in categories[key[2]]:
            from .categories import DEFINITIONS
            if item['suggested_value'] not in DEFINITIONS[key[2]]:raise ValueError('Invalid suggested label')
            item['uncertainty_reason']='Returned label is outside the enabled categories.'
            item['suggested_value']='unknown'
        if pass_number==2:
            candidates=item.get('candidate_evidence')
            if not isinstance(candidates,list) or len(candidates)<2 or any(not isinstance(c,dict) or not {'label','evidence','missing_evidence'}<=c.keys() or not str(c['evidence'] or c['missing_evidence']).strip() for c in candidates):
                raise ValueError('Second pass requires evidence or explicitly missing evidence for both candidate labels')
            if len({str(c['label']) for c in candidates})<2:raise ValueError('Second pass requires distinct candidate labels')
        # Ambiguity cannot be promoted to a definite value by the adapter.
        if item['uncertainty_reason'].strip():
            field=key[2]
            if field in ENUMS:item['suggested_value']='unknown'
            elif field in NUMBERS or field=='complete':item['suggested_value']=None
            elif field in ('game_clock','action_sequence','replay_of'):item['suggested_value']=''
        item['original_value']=primary_action(row) if key[2]=='primary_action' else row.get(key[2])
        result.append(item)
    return result


def analyze_possession(store,gid,pid,settings=None,backend=None):
    """Two passes, separate suggestions, never writes records or human labels."""
    settings=settings or Sampling();settings.validate()
    game=store.game(gid);parent,shots=_records(store,gid,pid)
    run_id=uuid.uuid4().hex;stamp=datetime.now(timezone.utc).isoformat()
    audit=dict(run_id=run_id,possession_id=pid,settings=asdict(settings),analysis_timestamp=stamp,policy_version=POLICY_VERSION,executed_calls=[],suggestion_ids=[])
    try:
        backend=backend or load_backend();audit['backend_version']=backend.version
        start,end=review_bounds(parent,game['duration_s'],settings.context_s)
        records={('possession',pid):parent,**{('shot',s['id']):s for s in shots}}
        request=dict(policy=POLICY,policy_version=POLICY_VERSION,game_id=gid,possession=parent,shots=shots,
                     output_contract=dict(required=['kind','record_id','field_name','suggested_value','evidence_start_s','evidence_end_s','observable_evidence','alternative_label','uncertainty_reason','needs_review'],
                         timestamps='original video seconds',second_pass='candidate_evidence: [{label,evidence,missing_evidence}, ...], at least two alternatives'),
                     field_options=dict(primary_action=ACTIONS,dribble_move=DRIBBLE_MOVES,shot_type=SHOT_TYPES,ending=ENDINGS,result=RESULTS,zone=ZONES,pressure=PRESSURES,player=[*game['roster'],'unknown'],live_status=['unknown','live','replay','interrupted']),
                     review_flags=validate_bundle(game,[parent],shots),pass_number=1)
        if backend.supports_video:
            limit=getattr(backend,'max_video_seconds',None)
            if not isinstance(limit,(int,float)) or end-start>limit:raise ValueError('Backend video duration limit missing/exceeded; whole-possession input is required')
            clip=review_clip(game['video_path'],start,end)
            audit['clip_path']=str(clip);audit['source_path']=game['video_path']
            media=dict(type='video',path=str(clip.resolve()),original_start_s=start,original_end_s=end,timestamp_offset_s=start)
            audit['evidence_method']='video_model'
        else:
            limit=getattr(backend,'max_frames',None)
            if type(limit) is not int or limit<2:raise ValueError('Frame backend must declare max_frames >= 2')
            coarse=frame_packet(game['video_path'],start,end,settings,limit=limit)
            audit['executed_calls'].append('locate')
            locations=backend.locate(dict(request,media=coarse,purpose='Locate screens, dribble changes, resets, catches, gathers, releases, rebounds and cuts only; do not label tactics from coarse frames'))
            if not isinstance(locations,dict) or not isinstance(locations.get('events'),list):raise ValueError('locate must return events: [{timestamp_s, event}]')
            events=[s['video_s'] for s in shots]+[e['timestamp_s'] for e in locations['events']]
            media=frame_packet(game['video_path'],start,end,settings,events,limit=limit)
            clip=review_clip(game['video_path'],start,end)
            audit['clip_path']=str(clip);audit['source_path']=game['video_path']
            audit['evidence_method']='timestamped_frame_model'
        request['media']=media;audit['media']=media
        stat=Path(game['video_path']).stat() if Path(game['video_path']).is_file() else None
        audit['source_stat']={'size_bytes':stat.st_size,'mtime_ns':stat.st_mtime_ns} if stat else None
        request['cut_hints']=media.get('cut_hints',[])
        from .categories import snapshot
        audit['categories']=snapshot(store)
        categories=audit['categories']['definitions']
        request['category_definitions']=categories
        request['field_options'].update({k:list(v) for k,v in categories.items()})
        request['label_restriction']='Use supported field_options only. Unsupported labels must remain unknown with original category described in evidence.'
        audit['executed_calls'].append('analyze_pass_1')
        first=validate_response(backend.analyze(request),records,start,end,1,categories)
        # Contradictory proposals and existing consistency flags require a second look.
        projected={key:dict(row) for key,row in records.items()}
        for item in first:projected[(item['kind'],item['record_id'])][item['field_name']]=item['suggested_value']
        conflicts=validate_bundle(game,[projected[('possession',pid)]],[v for k,v in projected.items() if k[0]=='shot'])
        targets=[s for s in first if s['alternative_label'] is not None or s['uncertainty_reason'] or blank(s['suggested_value'])]
        if conflicts:targets=first
        second=[]
        if targets:
            request2=dict(request,pass_number=2,candidates=targets,review_flags=conflicts,
                          instruction='Target the ambiguous/conflicting fields. Compare both candidates using observable evidence; include candidate_evidence for each. Omitted targets remain unresolved. Agreement is not independent verification.')
            if not backend.supports_video:
                targeted=[(s['evidence_start_s']+s['evidence_end_s'])/2 for s in targets]
                request2['media']=frame_packet(game['video_path'],start,end,settings,events+targeted,limit=limit)
                audit['second_pass_media']=request2['media']
            audit['executed_calls'].append('analyze_pass_2')
            second=validate_response(backend.analyze(request2),records,start,end,2,categories)
            for item in second:
                target=next((s for s in targets if (s['kind'],s['record_id'],s['field_name'])==(item['kind'],item['record_id'],item['field_name'])),None)
                if target is None:raise ValueError('Second pass returned a field outside its targets')
                expected={str(v) for v in (target['candidate_label'],target['alternative_label']) if v is not None}
                if len(expected)>=2 and not expected<={str(c['label']) for c in item['candidate_evidence']}:
                    raise ValueError('Second pass must address the requested competing labels')
        first_values={(s['kind'],s['record_id'],s['field_name']):s['suggested_value'] for s in first}
        second_values={(s['kind'],s['record_id'],s['field_name']):s['suggested_value'] for s in second}
        disagreements={k for k,v in second_values.items() if k in first_values and v!=first_values[k]}
        # Roll back the entire suggestion batch if one proposal is invalid.
        store.db.execute('SAVEPOINT inference_batch')
        try:
            current={(kind,row['id']):row for kind in ('possession','shot') for row in store.records(gid,kind)}
            if any(current.get(key,{}).get('revision')!=row['revision'] for key,row in records.items()):raise ValueError('Annotations changed during inference; rerun with current labels')
            for n,items in ((1,first),(2,second)):
                for item in items:
                    metadata=dict(item,run_id=run_id,pass_number=n,backend_version=backend.version,
                        analysis_timestamp=stamp,policy_version=POLICY_VERSION,evidence_method=audit['evidence_method'],
                        disagreement=(item['kind'],item['record_id'],item['field_name']) in disagreements)
                    seq=store.add_suggestion(gid,item['kind'],item['record_id'],item['field_name'],item['suggested_value'],
                        item['evidence_start_s'],item['evidence_end_s'],backend.version,item['observable_evidence'],'AI',metadata,_commit=False)
                    audit['suggestion_ids'].append(seq)
            store.db.execute('RELEASE inference_batch');store.db.commit()
        except Exception:
            store.db.execute('ROLLBACK TO inference_batch');store.db.execute('RELEASE inference_batch');audit['suggestion_ids']=[];raise
        audit['status']='completed';audit['model_disagreements']=len(disagreements)
        audit['second_pass_unanswered']=[list((s['kind'],s['record_id'],s['field_name'])) for s in targets if (s['kind'],s['record_id'],s['field_name']) not in second_values]
        return audit
    except Exception as exc:
        audit['status']='failed' if audit['executed_calls'] else 'blocked';audit['error']=str(exc)
        raise
    finally:
        with store.db:store.db.execute('INSERT INTO analysis_runs(game_id,payload) VALUES (?,?)',(gid,json.dumps(audit,ensure_ascii=False,allow_nan=False)))
