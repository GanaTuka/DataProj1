"""Experimental court projection for a reviewed Poland camera passage."""
import json
from pathlib import Path

import cv2
import numpy as np

from .attack_video import clip_path
from .jerseys import kit_on_court

INTERVAL = (82.,89.)
MADE_ATTACK = (72.3,89.5)
SOURCE = 'fc10a099486b5b842ebcff9109ca6d19cafd05d1360be38dc3079430799575f1'
# Approximate lane intersections marked on the 82.00 s reference image (960 × 540).
IMAGE_POINTS = [[271,352],[480,315],[448,427],[728,371]]
LANE_POINTS = [[5.05,0],[9.95,0],[5.05,5.8],[9.95,5.8]]


def output_path(cfg, interval=INTERVAL):
    return clip_path(cfg,*interval).with_suffix('.tracked-court.json')


def court_projection(cap):
    """Return an approximate transform for frames matching the Poland reference view."""
    orb=cv2.ORB_create(2200)
    matcher=cv2.BFMatcher(cv2.NORM_HAMMING)
    to_court=cv2.getPerspectiveTransform(np.float32(IMAGE_POINTS),np.float32(LANE_POINTS))
    cap.set(cv2.CAP_PROP_POS_MSEC,82000)
    ok, image=cap.read()
    if not ok:
        raise ValueError('Cannot decode reference frame')
    gray=cv2.cvtColor(cv2.resize(image,(960,540)),cv2.COLOR_BGR2GRAY)
    mask=np.zeros_like(gray)
    mask[:205]=255
    reference,reference_desc=orb.detectAndCompute(gray,mask)

    def project(frame, pts):
        gray=cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY)
        mask=np.zeros_like(gray)
        mask[:205]=255
        kp,desc=orb.detectAndCompute(gray,mask)
        if abs(pts-82)<.005:
            warp=np.eye(3)
        else:
            if desc is None or reference_desc is None:return None
            pairs=[m for pair in matcher.knnMatch(desc,reference_desc,k=2) if len(pair)==2
                   for m,n in [pair] if m.distance<.72*n.distance]
            if len(pairs)<25:return None
            warp,inliers=cv2.findHomography(
                np.float32([kp[m.queryIdx].pt for m in pairs]),
                np.float32([reference[m.trainIdx].pt for m in pairs]),cv2.RANSAC,2.0)
            if warp is None or inliers.sum()<25 or inliers.mean()<.55:return None
        return to_court @ warp

    return project


def build(cfg, interval=INTERVAL):
    from ultralytics import YOLO

    from .video import file_hash
    if cfg['source_sha256']!=SOURCE or file_hash(cfg['registration']['video_path'])!=SOURCE:
        raise ValueError('The marked reference applies to the original Poland video')
    if file_hash('yolo11n.pt')!=cfg['detector_sha256']:
        raise ValueError('Detector weights differ from the generation')
    model=YOLO('yolo11n.pt')
    cap=cv2.VideoCapture(cfg['registration']['video_path'],cv2.CAP_FFMPEG,[cv2.CAP_PROP_N_THREADS,2])
    points=[]
    samples=aligned=0
    try:
        project = court_projection(cap)
        start,end=interval
        cap.set(cv2.CAP_PROP_POS_MSEC,start*1000)
        for index in range(round((end-start)*50)):
            if not cap.grab():break
            if index%5:continue
            ok,frame=cap.retrieve()
            if not ok:continue
            pts=cap.get(cv2.CAP_PROP_POS_MSEC)/1000
            if not start<=pts<end:continue
            samples+=1
            frame=cv2.resize(frame,(960,540))
            tracks=model.track(frame,classes=[0],imgsz=960,conf=.15,verbose=False,
                               persist=True,tracker='bytetrack.yaml')[0]
            matrix = project(frame, pts)
            if matrix is None:
                continue
            aligned+=1
            hsv=cv2.cvtColor(frame,cv2.COLOR_BGR2HSV)
            for box in tracks.boxes:
                bounds=box.xyxy[0].tolist()
                if box.id is None or not kit_on_court(hsv,bounds,cfg['registration']['kit_colors']['team']):
                    continue
                x,_,u,v=bounds
                xy=cv2.perspectiveTransform(np.float32([[[(x+u)/2,v]]]),matrix)[0,0]
                if 0<=xy[0]<=15 and 0<=xy[1]<=11:
                    points.append([pts,float(xy[0]),float(xy[1]),int(box.id.item())])
    finally:
        cap.release()
    path=output_path(cfg,interval)
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps(dict(samples=samples,aligned=aligned,points=points)))
    temp.replace(path)
    return path
