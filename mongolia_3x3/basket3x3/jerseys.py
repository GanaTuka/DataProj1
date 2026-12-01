"""Suggest team tracks in wide-angle footage on a neutral gray court."""
from collections import Counter
import cv2
import numpy as np


def blue_on_court(hsv, box):
    height,width=hsv.shape[:2]
    x1,y1,x2,y2=map(int,box)
    w,h=x2-x1,y2-y1
    if h<height*.09 or y2>=height*.985 or w<=0:
        return False
    torso=hsv[max(0,y1+h//5):min(height,y1+h//2),max(0,x1+w//4):min(width,x2-w//4)]
    x=(x1+x2)//2
    floor=hsv[max(0,y2):min(height,y2+max(3,h//12)),max(0,x-w//3):min(width,x+w//3+1)]
    if not torso.size or not floor.size:
        return False
    shorts=hsv[max(0,y1+h//2):min(height,y1+3*h//5),max(0,x1+w//4):min(width,x2-w//4)]
    blue=cv2.inRange(torso,(97,65,35),(137,255,255))
    gray=cv2.inRange(floor,(0,0,65),(179,55,225))
    kit = np.mean(blue>0)>=.23 or (np.mean(blue>0)>=.08 and shorts.size and np.mean(cv2.inRange(shorts,(97,65,35),(137,255,255))>0)>=.45)
    return kit and np.mean(gray>0)>=.55


def candidates(source,tracks):
    frames=sorted(tracks.frame.unique())
    selected=frames[::max(1,len(frames)//20)]
    seen,hits=Counter(),Counter()
    cap=cv2.VideoCapture(str(source))
    try:
        for idx,group in tracks[tracks.frame.isin(selected)].groupby("frame"):
            cap.set(cv2.CAP_PROP_POS_FRAMES,int(idx))
            ok,image=cap.read()
            if not ok:raise ValueError("Cannot read jersey evidence from the original video")
            hsv=cv2.cvtColor(image,cv2.COLOR_BGR2HSV)
            for r in group.itertuples():
                seen[r.track_id]+=1
                if blue_on_court(hsv,(r.x1,r.y1,r.x2,r.y2)):hits[r.track_id]+=1
    finally:cap.release()
    return sorted(int(i) for i,n in hits.items() if n>=3 and n/seen[i]>=.40)
