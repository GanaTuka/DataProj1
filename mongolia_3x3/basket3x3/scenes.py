"""Local camera-transition evidence in original video seconds. No event writes."""
import hashlib
import json
import math
import re
import subprocess
import time
from pathlib import Path

from .plays import eligible
from .video import file_hash, inspect_video


def scan_window(path, start, end, fps, threshold):
    # Warm up the two frame differences used by scdet across checkpoint edges.
    seek = max(0, start - 3 / fps)
    graph = (f"select='isnan(prev_selected_t)+gte(t-prev_selected_t,{1/fps})',"
             f"scale=160:90,scdet=t={threshold},metadata=mode=print:file=-")
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-threads', '2', '-ss', str(seek),
           '-t', str(end-seek), '-i', str(path), '-map', '0:v:0', '-an',
           '-vf', graph, '-f', 'null', '-']
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode:
        raise ValueError('Camera scan failed: '+proc.stderr[-500:])
    cuts = []
    samples = 0
    for block in proc.stdout.split('frame:')[1:]:
        pts = float(re.search(r'pts_time:([\d.e+-]+)', block)[1]) + seek
        if start <= pts < end:
            samples += 1
            if 'lavfi.scd.time=' in block and pts > 0:
                cuts.append(dict(time_s=round(pts, 6), score=float(re.search(r'scd.score=([\d.]+)', block)[1])))
    if not samples:
        raise ValueError('No decoded samples in requested interval')
    return dict(samples=samples, cuts=cuts)


def scan_match(store, gid, fps=2, threshold=12, limit=None, progress=None):
    if not 1 <= fps <= 8 or not 1 <= threshold <= 100 or (limit is not None and limit < 1):
        raise ValueError('Invalid sampling rate, threshold or window limit')
    path = Path(store.game(gid)['video_path'])
    meta = inspect_video(path)
    from .frame_manifest import probe
    from fractions import Fraction
    stream = probe(path)
    # Container duration can include trailing audio.
    reported=stream.get('duration')
    duration=float(reported) if reported and reported!='N/A' else meta['duration_s']
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError('Video stream has no positive duration')
    stat = path.stat()
    fingerprint=file_hash(path)
    config = dict(version=1, source_sha256=fingerprint, duration_s=duration,
                  stream_time_base=str(Fraction(stream['time_base'])), fps=fps, threshold=threshold,
                  window_s=60, size=[160,90], ffmpeg=subprocess.check_output(
                      ['ffmpeg','-version'], text=True).splitlines()[0])
    key = hashlib.sha256(json.dumps([gid,config],sort_keys=True).encode()).hexdigest()
    planned = math.ceil(duration/60)
    processed = 0
    for idx in range(planned):
        old = store.db.execute('SELECT status FROM scene_windows_v1 WHERE job=? AND idx=?',(key,idx)).fetchone()
        if old and old[0]=='completed':
            continue
        start, end = 60*idx, min(60*(idx+1), duration)
        begin = time.monotonic()
        try:
            data = scan_window(path,start,end,fps,threshold)
            if path.stat().st_mtime_ns != stat.st_mtime_ns or path.stat().st_size != stat.st_size:
                raise ValueError('Source changed during scan')
            status = 'completed'
        except (ValueError, OSError) as exc:
            data, status = dict(error=str(exc)), 'failed'
        with store.db:
            store.db.execute("""INSERT INTO scene_windows_v1 VALUES(?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(job,idx) DO UPDATE SET status=excluded.status,payload=excluded.payload,
                elapsed_s=excluded.elapsed_s WHERE scene_windows_v1.status!='completed'""",
                (key,idx,gid,json.dumps(config),start,end,status,json.dumps(data),time.monotonic()-begin,planned))
        if progress: progress(idx+1,planned)
        if status=='failed': raise ValueError(data['error'])
        processed += 1
        if processed == limit: break
    return dict(job=key, planned=planned, processed_this_run=processed, completed=store.db.execute(
        "SELECT count(*) FROM scene_windows_v1 WHERE job=? AND status='completed'",(key,)).fetchone()[0])


def camera_segments(windows):
    """Checkpoint edges are not camera cuts. Gaps are never bridged."""
    segments = []
    for start,end,status,data in sorted(windows,key=lambda w:w[0]):
        if status != 'completed': continue
        cuts = sorted({v['time_s'] for v in data['cuts'] if start<=v['time_s']<end})
        edges = sorted({start,end,*cuts})
        if segments and segments[-1][1]==start and start not in cuts:
            segments[-1][1]=edges[1]
            edges=edges[1:]
        segments.extend([a,b] for a,b in zip(edges,edges[1:]))
    return segments


def tracking_intervals(segments, plays, replay_intervals, team):
    for p in plays:
        window=p.get('tracking_window')
        if not eligible(p) or not window or p.get('team') not in (team,None,'','unknown'): continue
        for a,b in segments:
            start=max(a,window[0],p['start_s'])
            end=min(b,window[1],p['end_s'])
            if end-start>=1 and not any(x<end and y>start for x,y in replay_intervals):
                yield dict(possession_id=p['id'],start_s=start,end_s=end,
                           evidence='Reviewed live court interval within candidate camera segment')


def stored_windows(store, gid):
    rows = store.db.execute("""SELECT job,idx,config,start_s,end_s,status,payload,elapsed_s,planned
        FROM scene_windows_v1 WHERE game_id=? ORDER BY job,idx""",(gid,))
    return [dict(job=job,index=idx,config=json.loads(cfg),start_s=a,end_s=b,status=status,
                 evidence=json.loads(payload),elapsed_s=elapsed,planned=planned)
            for job,idx,cfg,a,b,status,payload,elapsed,planned in rows]


def court_proposals(path, segments):
    """Experimental wide-view cue for neutral courts with visible painted lines."""
    import cv2
    import numpy as np
    cap=cv2.VideoCapture(str(path))
    if not cap.isOpened():raise ValueError('Original video unavailable')
    proposals=[]
    try:
        for a,b in segments:
            if b-a<2:continue
            votes=[]
            for frac in (.25,.5,.75):
                cap.set(cv2.CAP_PROP_POS_MSEC,1000*(a+(b-a)*frac))
                ok,image=cap.read()
                if not ok:continue
                rgb=cv2.resize(image,(320,180),interpolation=cv2.INTER_AREA)
                hsv=cv2.cvtColor(rgb,cv2.COLOR_BGR2HSV)[90:165,24:296]
                floor=cv2.inRange(hsv,(0,0,70),(179,55,225))
                lines=cv2.Canny(hsv[:,:,2],65,155)
                painted=cv2.HoughLinesP(lines,1,np.pi/180,24,minLineLength=32,maxLineGap=4)
                diagonal=any(abs(y2-y1)>4 and abs(x2-x1)>12 for x1,y1,x2,y2 in
                             (() if painted is None else painted[:,0]))
                votes.append(dict(sample_s=cap.get(cv2.CAP_PROP_POS_MSEC)/1000,
                                  neutral_fraction=round(float(np.mean(floor>0)),3),diagonal_line=diagonal))
            positive=sum(v['neutral_fraction']>=.46 and v['diagonal_line'] for v in votes)
            proposals.append(dict(start_s=a,end_s=b,scene='court view candidate' if positive>=2 else 'unknown',
                                  team_control='unknown',live_status='unknown',samples=votes))
    finally:cap.release()
    return proposals


def scan_courts(store, game, job, segments, source_hash, progress=None):
    """Cache independently sampled segments; new cuts only invalidate affected intervals."""
    if file_hash(game['video_path'])!=source_hash:raise ValueError('Camera evidence belongs to another source version')
    for i,(a,b) in enumerate(segments):
        if b-a<2:continue
        key=hashlib.sha256(json.dumps(['neutral-court-v1',game['id'],job,a,b]).encode()).hexdigest()
        if not store.db.execute("SELECT 1 FROM analysis_runs WHERE game_id=? AND json_extract(payload,'$.run_id')=?",
                                (game['id'],key)).fetchone():
            data=court_proposals(game['video_path'],[(a,b)])[0]
            record=dict(data,run_id=key,workflow='neutral_court_v1',source_sha256=source_hash,scene_job=job,status='completed')
            with store.db:
                store.db.execute("""INSERT INTO analysis_runs(game_id,payload) SELECT ?,? WHERE NOT EXISTS
                    (SELECT 1 FROM analysis_runs WHERE game_id=? AND json_extract(payload,'$.run_id')=?)""",
                    (game['id'],json.dumps(record),game['id'],key))
        if progress:progress(i+1,len(segments))
