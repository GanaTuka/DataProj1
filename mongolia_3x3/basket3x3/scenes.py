import re
import subprocess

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


def court_cues(image):
    import cv2
    import numpy as np
    rgb=cv2.resize(image,(320,180),interpolation=cv2.INTER_AREA)
    hsv=cv2.cvtColor(rgb,cv2.COLOR_BGR2HSV)[90:165,24:296]
    floor=cv2.inRange(hsv,(0,0,70),(179,55,225))
    lines=cv2.Canny(hsv[:,:,2],65,155)
    painted=cv2.HoughLinesP(lines,1,np.pi/180,24,minLineLength=32,maxLineGap=4)
    diagonal=any(abs(y2-y1)>4 and abs(x2-x1)>12 for x1,y1,x2,y2 in
                 (() if painted is None else painted[:,0]))
    return float(np.mean(floor>0)),diagonal


def court_proposals(path, segments):
    """Experimental wide-view cue for neutral courts with visible painted lines."""
    import cv2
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
                neutral,diagonal=court_cues(image)
                votes.append(dict(sample_s=cap.get(cv2.CAP_PROP_POS_MSEC)/1000,
                                  neutral_fraction=round(neutral,3),diagonal_line=diagonal))
            positive=sum(v['neutral_fraction']>=.46 and v['diagonal_line'] for v in votes)
            proposals.append(dict(start_s=a,end_s=b,scene='court view candidate' if positive>=2 else 'unknown',
                                  team_control='unknown',live_status='unknown',samples=votes))
    finally:cap.release()
    return proposals
