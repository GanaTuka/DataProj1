"""Render selected-team tracking on each decoded frame of reviewed attacks."""
import argparse
import json
from itertools import combinations
from pathlib import Path
import subprocess
import tempfile

import cv2

from .generation import connect
from .jerseys import kit_on_court
from .video import file_hash

MANIFEST = Path(__file__).resolve().parents[1] / 'docs/film_examples/poland-attacks.json'


def attacks(cfg):
    data = json.loads(MANIFEST.read_text())
    if data['source_sha256'] != cfg['source_sha256']:
        return []
    left, right = cfg['interval']
    return [(a,b) for a,b in data['intervals'] if left <= a < b <= right]


def clip_path(cfg, a, b):
    return Path('outputs/autonomous/attacks') / cfg['source_sha256'] / f'{a:g}-{b:g}.mp4'


def build(cfg, intervals=None):
    from ultralytics import YOLO

    source = cfg['registration']['video_path']
    if file_hash(source) != cfg['source_sha256'] or file_hash('yolo11n.pt') != cfg['detector_sha256']:
        raise ValueError('Video or detector fingerprint mismatch')
    color = cfg['registration']['kit_colors']['team']
    model = YOLO('yolo11n.pt')
    cap = cv2.VideoCapture(source, cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS,2])
    try:
        fps = cap.get(cv2.CAP_PROP_FPS)
        if fps <= 0:
            raise ValueError('Cannot read source frame rate')
        for a,b in attacks(cfg) if intervals is None else intervals:
            output = clip_path(cfg,a,b)
            if output.is_file():
                continue
            for tracker in getattr(getattr(model,'predictor',None),'trackers',[]):
                tracker.reset()
            output.parent.mkdir(parents=True,exist_ok=True)
            cap.set(cv2.CAP_PROP_POS_MSEC,a*1000)
            with tempfile.TemporaryDirectory(dir=output.parent) as temp:
                target = Path(temp)/'attack.mp4'
                cmd=['ffmpeg','-loglevel','error','-f','rawvideo','-pix_fmt','bgr24','-s','960x540',
                     '-r',str(fps),'-i','-','-c:v','libx264','-preset','veryfast','-pix_fmt','yuv420p',
                     '-movflags','+faststart','-threads','2',str(target)]
                with subprocess.Popen(cmd,stdin=subprocess.PIPE) as proc:
                    count=0
                    while True:
                        ok,img=cap.read()
                        if not ok:
                            break
                        pts=cap.get(cv2.CAP_PROP_POS_MSEC)/1000
                        if pts>=b:
                            break
                        if pts<a:
                            continue
                        result=model.track(img,classes=[0],imgsz=960,conf=.15,verbose=False,
                                           persist=True,tracker='bytetrack.yaml',**({'device':'cpu'} if intervals is not None else {}))[0]
                        hsv=cv2.cvtColor(img,cv2.COLOR_BGR2HSV)
                        visible=[]
                        for box in result.boxes:
                            bounds=box.xyxy[0].tolist()
                            if not kit_on_court(hsv,bounds,color):
                                continue
                            x,y,u,v=map(round,bounds)
                            cv2.rectangle(img,(x,y),(u,v),(220,140,35),3)
                            if box.id is not None:
                                visible.append(((x+u)//2,v))
                                cv2.putText(img,f'T{int(box.id.item())}',(x,max(24,y-5)),0,.85,(255,200,70),2)
                        if intervals is not None and 2<=len(visible)<=3:
                            for first,second in combinations(visible,2):
                                cv2.line(img,first,second,(245,205,85),3,cv2.LINE_AA)
                            for foot in visible:
                                cv2.circle(img,foot,7,(245,205,85),-1,cv2.LINE_AA)
                        cv2.putText(img,f'{pts:.2f} s',(30,55),0,1.3,(0,235,255),3)
                        proc.stdin.write(cv2.resize(img,(960,540)).tobytes())
                        count+=1
                    proc.stdin.close()
                    if proc.wait() or abs(count-(b-a)*fps)>2:
                        raise ValueError(f'Incomplete video for {a:g}–{b:g}: {count} frames')
                target.replace(output)
            print(output,count,flush=True)
    finally:
        cap.release()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('generation')
    args=parser.parse_args()
    with connect() as db:
        row=db.execute('select config from runs where id=?',(args.generation,)).fetchone()
        if row is None:
            parser.error('Unknown generation')
        build(json.loads(row[0]))
