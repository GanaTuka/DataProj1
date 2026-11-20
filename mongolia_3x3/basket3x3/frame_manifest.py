"""Original-pixel frame samples. Presentation timestamps are in video stream time base."""
import hashlib
import json
import re
import subprocess
from fractions import Fraction
from pathlib import Path
from .plays import export_rows


def probe(path):
    data=subprocess.run(['ffprobe','-v','error','-select_streams','v:0','-show_entries',
        'stream=width,height,time_base,start_pts','-of','json',str(path)],capture_output=True,check=True,text=True)
    return json.loads(data.stdout)['streams'][0]


def manifest(store,gid):
    game=store.game(gid);path=Path(game['video_path'])
    stat=path.stat()
    stream=probe(path)
    digest=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):digest.update(chunk)
    if path.stat().st_mtime_ns!=stat.st_mtime_ns:raise ValueError('Source changed while fingerprinting')
    ps,shots=export_rows(store,gid);parents={p['id']:p for p in ps}
    bucket=int(hashlib.sha256(gid.encode()).hexdigest()[:8],16)%10
    attempts=[]
    for shot in shots:
        p=parents[shot['possession_id']]
        attempts.append(dict(play_id=p['play_id'],possession_id=p['id'],attempt_id=shot['id'],
            possession_interval=[p['start_s'],p['end_s']],release_s=shot['video_s'],release_interval=shot.get('release_interval'),
            outcome_interval=shot.get('outcome_interval'),camera_segment=shot.get('camera_segment'),
            live_status=shot.get('live_status','unknown'),status=shot['status'],duplicate_of=shot.get('duplicate_of'),
            label_source=shot.get('label_source',shot['annotator']),result=shot['result'],awarded_points=shot['awarded_points']))
    return dict(version=1,match_id=gid,source=str(path),sha256=digest.hexdigest(),source_size=stat.st_size,source_mtime_ns=stat.st_mtime_ns,stream=stream,
        transform=dict(crop=None,resize=None,autorotate=False),split='test' if bucket==0 else 'validation' if bucket==1 else 'train',
        plays=[dict(play_id=p['play_id'],possession_id=p['id'],start_s=p['start_s'],end_s=p['end_s']) for p in ps],attempts=attempts,
        box_classes=['player','ball','rim'],frame_states=['unlabeled','reviewed_empty','model_proposals','reviewed_boxes'])


def extract_sample(data,attempt_id,out):
    attempt=next(s for s in data['attempts'] if s['attempt_id']==attempt_id)
    stat=Path(data['source']).stat()
    if (stat.st_size,stat.st_mtime_ns)!=(data['source_size'],data['source_mtime_ns']):raise ValueError('Source changed. Prepare a fresh manifest.')
    root=Path(out);root.mkdir(parents=True,exist_ok=False)
    release=attempt['release_s']
    times=dict(release=release,flight_candidate=release+.35,rim_candidate=(attempt.get('outcome_interval') or [release+1])[0],
               background_candidate=max(0,release-2))
    stream=data['stream'];base=Fraction(stream['time_base']);origin=stream.get('start_pts',0)
    frames=[]
    for purpose,t in times.items():
        dest=root/(purpose+'.png')
        proc=subprocess.run(['ffmpeg','-nostdin','-v','info','-copyts','-noautorotate','-ss',str(t),'-i',data['source'],
            '-map','0:v:0','-vf','showinfo','-frames:v','1','-threads','1',str(dest)],capture_output=True,text=True,check=True)
        match=re.search(r'n:\s*0\s+pts:\s*(-?\d+)',proc.stderr)
        if not match or not dest.is_file():raise ValueError('Could not align extracted frame to a decoded PTS')
        pts=int(match[1])
        frames.append(dict(file=dest.name,purpose=purpose,requested_s=t,pts=pts,original_s=float((pts-origin)*base),
                           play_id=attempt['play_id'],attempt_id=attempt_id,camera_segment=attempt['camera_segment']))
    (root/'manifest.json').write_text(json.dumps(dict(data,frames=frames),indent=2))
    (root/'boxes.json').write_text(json.dumps([dict(file=f['file'],state='unlabeled',boxes=[]) for f in frames],indent=2))
    return root
