"""Loopback-only Ollama vision inference on chronological, numbered original frames."""
import base64
import json
import hashlib
import re
import urllib.error
import urllib.request
import cv2
import numpy as np

URL='http://127.0.0.1:11434/api/'
KINDS=('gain_control','release','free_throw_release','offensive_rebound','end_control')
TEAMS=('team','opponent','unknown')
RESULTS=('made','missed','blocked','unknown')
LIVE=('live','replay','unknown')
FIELDS={'kind':{'enum':list(KINDS)},'frame':{'type':'integer','minimum':1},'team':{'enum':list(TEAMS)},
        'outcome':{'enum':list(RESULTS)},'value':{'enum':[0,1,2]},'live':{'enum':list(LIVE)},
        'outcome_frame':{'type':'integer','minimum':0},'note':{'type':'string','minLength':1,'maxLength':240}}
SCHEMA={'type':'object','required':['events'],'properties':{'events':{'type':'array','maxItems':12,
        'items':{'type':'object','properties':FIELDS,'required':list(FIELDS),'additionalProperties':False}}},'additionalProperties':False}


def api(route,data=None,timeout=120):
    req=urllib.request.Request(URL+route,data=json.dumps(data).encode() if data is not None else None,
                               headers={'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(req,timeout=timeout) as resp:return json.load(resp)
    except urllib.error.HTTPError as e:
        detail=e.read(1000).decode(errors='replace')
        raise ValueError(f'Ollama {route} HTTP {e.code}: {detail}') from e
    except (OSError,ValueError) as e:raise ValueError(f'Ollama {route} unavailable: {e}') from e


def model_info(model):
    show=api('show',{'model':model},10)
    if show.get('remote_model') or show.get('remote_host') or model.endswith(':cloud'):
        raise ValueError('Only installed local vision weights may process original images')
    if 'vision' not in show.get('capabilities',[]):raise ValueError(f'{model} lacks vision capability')
    tag=model if ':' in model else model+':latest'
    found=next((x for x in api('tags',timeout=10)['models'] if x['name']==tag),None)
    if not found:raise ValueError('Local model digest unavailable')
    return dict(model=tag,digest=found['digest'],capabilities=show['capabilities'])


def iter_frames(cap,start,end,count,phase=.25):
    seen=set()
    for i in range(count):
        target=start+(i+phase)*(end-start)/count
        # Seek once per passage; successive native frames keep original presentation times.
        if i==0:cap.set(cv2.CAP_PROP_POS_MSEC,start*1000)
        ok=False
        while cap.grab():
            pts=cap.get(cv2.CAP_PROP_POS_MSEC)/1000
            if pts>=target:
                if pts<end:ok,img=cap.retrieve()
                break
        if not ok:continue
        idx=int(cap.get(cv2.CAP_PROP_POS_FRAMES))-1
        t=cap.get(cv2.CAP_PROP_POS_MSEC)/1000
        if idx in seen or not start<=t<end:continue
        seen.add(idx)
        yield dict(frame_index=idx,time_s=t),img
    if not seen:raise ValueError(f'No original frames decoded in {start:g}–{end:g} s')


def frames(cap,start,end,count,phase=.25):
    return list(iter_frames(cap,start,end,count,phase))


def observe(model,game,samples,role,protocol=4):
    tiles=[]
    for i,(_,img) in enumerate(samples,1):
        tile=cv2.resize(img,(320,180))
        cv2.rectangle(tile,(0,0),(32,24),(0,0,0),-1)
        cv2.putText(tile,str(i),(2,19),cv2.FONT_HERSHEY_SIMPLEX,.6,(255,255,255),2)
        tiles.append(tile)
    while len(tiles)%3:tiles.append(np.zeros_like(tiles[0]))
    sheet=np.vstack([np.hstack(tiles[i:i+3]) for i in range(0,len(tiles),3)])
    ok,jpeg=cv2.imencode('.jpg',sheet)
    if not ok:raise ValueError('Image encoding failed')
    prompt=(f"Read the numbered frames chronologically. Selected team {game['team']}, opponent {game['opponent']}. "
        f"Registered jersey colors: {game.get('kit_colors',{})}. List only visible control gains, releases, offensive rebounds or control ends. "
        "An attempt requires visible shooting action; a raised arm alone is insufficient. Use the panel number. For each event write one brief note describing the visible movement in that panel. Omit events without observable evidence. "
        "A result needs a later visible rim or rebound observation. outcome_frame=0, value=0 and unknown mean insufficient evidence. "
        "Free throw requires visible foul-line setup. Never infer team from possession order. Return an empty events list for no clear event. "
        f"Task: {role}. Return JSON.")
    limit=500
    if protocol>=5:
        limit=1536
        prompt+=(" Use one short sentence per note. Describe only visible ball movement. "
                 "Classify live when the sequence visibly shows continuous game action, replay when "
                 "replay graphics or a repeated action supports it, otherwise unknown. "
                 "For a release cite the panel where the ball leaves the hand. For a made shot cite "
                 "a later panel showing passage through the rim. Use missed only with a visible miss. "
                 "Do not label a rebound from a stationary player's pose.")
    data=api('chat',dict(model=model,messages=[dict(role='user',content=prompt,images=[base64.b64encode(jpeg).decode()])],
                         stream=False,**({'think':False} if 'qwen3' in model else {}),format=SCHEMA,options=dict(temperature=0,num_predict=limit)),timeout=300)
    raw=data['message']['content']
    meta=dict(raw=raw,output_limit=limit,done_reason=data.get('done_reason'),prompt=prompt,encoding='chronological JPEG contact sheet',opencv=cv2.__version__,
              sheet_sha256=hashlib.sha256(jpeg.tobytes()).hexdigest(),schema=SCHEMA,frames=[f for f,_ in samples],model=data['model'],role=role,
              input_tokens=data.get('prompt_eval_count'),output_tokens=data.get('eval_count'),duration_ns=data.get('total_duration'))
    try:meta.update(parse_packet(raw,meta['frames'],truncated=protocol>=5 and data.get('done_reason')=='length'))
    except (ValueError,KeyError,TypeError) as exc:meta['error']=str(exc)
    if protocol>=5 and meta.get('events'):
        flag_repeated_releases(meta)
    return meta


def flag_repeated_releases(packet):
    groups = {}
    for event in packet['events']:
        if event['kind'] in ('release','free_throw_release'):
            key = (event['kind'],event['team'],' '.join(event['note'].casefold().split()))
            groups.setdefault(key,[]).append(event)
    disputed = [event for group in groups.values() if len(group)>1 for event in group]
    if disputed:
        packet['ambiguous_releases'] = disputed
        packet['events'] = [event for event in packet['events'] if event not in disputed]
        packet['error'] = (packet.get('error','')+' Repeated release descriptions; distinct attempts unestablished').strip()


def parse_packet(raw, frames, *, truncated=False):
    errors = []
    try:
        response = json.loads(raw)
    except json.JSONDecodeError:
        start = re.match(r'^\s*\{\s*"events"\s*:\s*\[\s*', raw)
        if not truncated or not start:
            raise
        # Recover only whole leading array elements; never repair an unfinished event.
        decoder = json.JSONDecoder()
        tail = raw[start.end():].lstrip()
        complete = []
        while tail and len(complete) <= 12:
            try:
                item, end = decoder.raw_decode(tail)
            except json.JSONDecodeError:
                break
            complete.append(item)
            tail = tail[end:].lstrip()
            if not tail.startswith(','):
                break
            tail = tail[1:].lstrip()
        response = {'events': complete}
        errors.append('Output limit reached; remaining observations unavailable')
    if not isinstance(response, dict) or not isinstance(response.get('events'), list):
        raise ValueError('Expected a JSON object containing an events array')
    if len(response['events']) > 12:
        raise ValueError('Invalid event list')
    events = []
    for index, item in enumerate(response['events']):
        try:
            events.extend(validate({'events': [item]}, frames))
        except (ValueError, TypeError, KeyError) as exc:
            errors.append(f'Event {index + 1}: {exc}')
    packet = {'events': sorted(events, key=lambda event: event['time_s'])}
    if errors:
        packet['error'] = '; '.join(errors)
    return packet


def validate(response,frames):
    events=response['events']
    if not isinstance(events,list) or len(events)>12:raise ValueError('Invalid event list')
    out=[]
    for item in events:
        if set(item)!=set(FIELDS):raise ValueError('Observation fields missing or unexpected')
        for key in ('kind','team','outcome','value','live'):
            if item[key] not in FIELDS[key]['enum'] or isinstance(item[key],bool):raise ValueError('Invalid '+key)
        i,j=item['frame'],item['outcome_frame']
        if type(i)!=int or type(j)!=int or not 1<=i<=len(frames) or not 0<=j<=len(frames):raise ValueError('Invalid evidence frame')
        if not isinstance(item['note'],str) or not item['note'].strip():raise ValueError('Missing observable evidence')
        if item['outcome']!='unknown' and j<=i:raise ValueError('Outcome needs a later frame')
        if item['kind']=='free_throw_release' and item['value']==2:raise ValueError('Free throw cannot be worth two points')
        out.append(dict(item,time_s=frames[i-1]['time_s'],frame_index=frames[i-1]['frame_index'],
                        outcome_s=frames[j-1]['time_s'] if j else None))
    return sorted(out,key=lambda r:r['time_s'])
