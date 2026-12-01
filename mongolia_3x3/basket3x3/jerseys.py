"""Kit appearance suggestions for wide shots of a neutral grey court."""
from collections import Counter
import cv2
import numpy as np

COLORS = {
    'blue': [((97,65,35),(137,255,255))],
    'red': [((0,75,45),(10,255,255)), ((168,75,45),(179,255,255))],
    'white': [((0,0,160),(179,55,255))],
    'yellow': [((18,80,70),(38,255,255))],
    'green': [((40,70,40),(90,255,255))],
}


def fraction(region, color):
    if not region.size: return 0.
    return sum(np.count_nonzero(cv2.inRange(region,lo,hi)) for lo,hi in COLORS[color])/region.shape[0]/region.shape[1]


def kit_on_court(hsv, box, color):
    height,width=hsv.shape[:2]
    x1,y1,x2,y2=map(int,box)
    w,h=x2-x1,y2-y1
    if h<height*.09 or y2>=height*.985 or w<=0:
        return False
    torso=hsv[max(0,y1+h//5):min(height,y1+h//2),max(0,x1+w//4):min(width,x2-w//4)]
    x=(x1+x2)//2
    floor=hsv[max(0,y2):min(height,y2+max(3,h//12)),max(0,x-w//3):min(width,x+w//3+1)]
    if not torso.size or not floor.size: return False
    shorts=hsv[max(0,y1+h//2):min(height,y1+3*h//5),max(0,x1+w//4):min(width,x2-w//4)]
    gray=cv2.inRange(floor,(0,0,65),(179,55,225))
    shirt=fraction(torso,color)
    return np.mean(gray>0)>=.55 and (shirt>=.23 or (shirt>=.08 and fraction(shorts,color)>=.45))


def blue_on_court(hsv, box):
    return kit_on_court(hsv,box,'blue')


def team_votes(source,tracks,colors):
    frames=sorted(tracks.frame.unique())
    selected=frames[::max(1,len(frames)//20)]
    seen=Counter()
    hits={side:Counter() for side in colors}
    cap=cv2.VideoCapture(str(source))
    try:
        for idx,group in tracks[tracks.frame.isin(selected)].groupby("frame"):
            cap.set(cv2.CAP_PROP_POS_FRAMES,int(idx))
            ok,image=cap.read()
            if not ok:raise ValueError("Cannot read jersey evidence from the original video")
            hsv=cv2.cvtColor(image,cv2.COLOR_BGR2HSV)
            for r in group.itertuples():
                seen[r.track_id]+=1
                for side,color in colors.items():
                    if color and kit_on_court(hsv,(r.x1,r.y1,r.x2,r.y2),color):hits[side][r.track_id]+=1
    finally:cap.release()
    result={side:[] for side in colors}
    for ident,total in sorted(seen.items()):
        sides=[side for side,counts in hits.items() if counts[ident]>=3 and counts[ident]/total>=.4]
        if len(sides)==1:result[sides[0]].append(int(ident))
    return result


def candidates(source,tracks):
    return team_votes(source,tracks,{'team':'blue'})['team']
