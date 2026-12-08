"""Team-colour candidates for every sampled frame of a generation."""
import argparse
import json
from pathlib import Path
import sqlite3

import cv2

from .generation import connect, records, identity
from .scenes import court_cues
from .jerseys import COLORS, kit_on_court
from .video import file_hash


def cache_path(run,cfg):
    key=identity([run,cfg['source_sha256'],cfg['detector_sha256'],cfg['registration'].get('kit_colors'),2])
    return Path('outputs/autonomous/team-frames')/(key+'.sqlite')


def likely_court(bgr):
    neutral,diagonal=court_cues(bgr)
    return neutral>=.46 and diagonal


def detect(model,bgr,color):
    if not likely_court(bgr):return []
    hsv=cv2.cvtColor(bgr,cv2.COLOR_BGR2HSV)
    result=model.predict(bgr,classes=[0],imgsz=1280,conf=.15,verbose=False)[0]
    return [dict(xyxy=b,track_id=None) for b in result.boxes.xyxy.tolist() if kit_on_court(hsv,b,color)]


def build(db,run):
    from ultralytics import YOLO
    row=db.execute('select config from runs where id=?',(run,)).fetchone()
    if row is None:raise ValueError('Unknown generation')
    cfg=json.loads(row[0]);game=cfg['registration'];source=game['video_path']
    color=game.get('kit_colors',{}).get('team')
    if color not in COLORS:raise ValueError('Register a supported team colour')
    if file_hash(source)!=cfg['source_sha256'] or file_hash('yolo11n.pt')!=cfg['detector_sha256']:
        raise ValueError('Video or detector fingerprint mismatch')
    frames=sorted((f['frame_index'],f['time_s']) for b in records(db,run,'objects') for f in b['frames'])
    if not frames:raise ValueError('No saved tracking samples')
    path=cache_path(run,cfg);path.parent.mkdir(parents=True,exist_ok=True)
    out=sqlite3.connect(path)
    cap=cv2.VideoCapture(source,cv2.CAP_FFMPEG,[cv2.CAP_PROP_N_THREADS,2])
    try:
        out.execute('create table if not exists frames(id integer primary key, pts real, boxes text)')
        done={r[0] for r in out.execute('select id from frames')}
        model=None
        for idx,pts in frames:
            if idx in done:continue
            if model is None:model=YOLO('yolo11n.pt')
            cap.set(cv2.CAP_PROP_POS_FRAMES,idx)
            ok,bgr=cap.read()
            if not ok or abs(cap.get(cv2.CAP_PROP_POS_MSEC)/1000-pts)>.005:raise ValueError(f'Frame alignment failed at {idx}')
            boxes=detect(model,bgr,color)
            with out:out.execute('insert or ignore into frames values(?,?,?)',(idx,pts,json.dumps(boxes)))
        return path
    finally:
        cap.release()
        out.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('generation')
    args=parser.parse_args()
    print(build(connect(),args.generation))
