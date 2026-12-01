"""Original-pixel frame samples. Presentation timestamps are in video stream time base."""
import json
import re
import subprocess
from fractions import Fraction
from pathlib import Path
from .plays import export_rows
from .video import file_hash


def probe(path):
    data=subprocess.run(['ffprobe','-v','error','-select_streams','v:0','-show_entries',
        'stream=width,height,time_base,start_pts,codec_name,avg_frame_rate,duration','-of','json',str(path)],capture_output=True,check=True,text=True)
    return json.loads(data.stdout)['streams'][0]


def manifest(store,gid):
    game=store.game(gid);path=Path(game['video_path'])
    stat=path.stat()
    stream=probe(path)
    fingerprint=file_hash(path)
    ps,shots=export_rows(store,gid);parents={p['id']:p for p in ps}
    bucket=int(fingerprint[:8],16)%10
    attempts=[]
    for shot in shots:
        p=parents[shot['possession_id']]
        attempts.append(dict(play_id=p['play_id'],possession_id=p['id'],attempt_id=shot['id'],
            possession_interval=[p['start_s'],p['end_s']],release_s=shot['video_s'],release_interval=shot.get('release_interval'),
            outcome_interval=shot.get('outcome_interval'),camera_segment=shot.get('camera_segment'),
            live_status=shot.get('live_status','unknown'),status=shot['status'],duplicate_of=shot.get('duplicate_of'),
            label_source=shot.get('label_source',shot['annotator']),result=shot['result'],awarded_points=shot['awarded_points']))
    return dict(version=2,match_id=gid,source=str(path),sha256=fingerprint,source_size=stat.st_size,source_mtime_ns=stat.st_mtime_ns,stream=stream,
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
    # Decode in presentation order; the frame number after an input seek is local.
    wanted={f['pts'] for f in frames}
    indexes={}
    cmd=['ffprobe','-v','error','-select_streams','v:0','-show_frames','-show_entries',
         'frame=best_effort_timestamp','-of','csv=p=0',data['source']]
    with subprocess.Popen(cmd,stdout=subprocess.PIPE,text=True) as child:
        idx=0
        try:
            for line in child.stdout:
                token=line.split(',')[0].strip()
                if token=='N/A':
                    idx+=1
                    continue
                if not token.lstrip('-').isdigit():continue
                tick=int(token)
                if tick in wanted:indexes[tick]=idx
                idx+=1
                if indexes.keys()==wanted:break
        finally:
            child.terminate()
    if indexes.keys()!=wanted:raise ValueError('Frame index could not be reconciled with decoded PTS')
    for frame in frames:frame['original_frame_index']=indexes[frame['pts']]
    (root/'manifest.json').write_text(json.dumps(dict(data,frames=frames),indent=2))
    (root/'boxes.json').write_text(json.dumps([dict(file=f['file'],state='unlabeled',boxes=[]) for f in frames],indent=2))
    return root
