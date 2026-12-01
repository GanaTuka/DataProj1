"""Render run-scoped player spacing on original camera frames."""
import hashlib
import itertools
import json
import os
import subprocess
import tempfile
from pathlib import Path
import cv2


def render(source, tracks, players, folder):
    selected = tracks[tracks.track_id.isin(map(int, players))]
    if selected.empty:
        raise ValueError("No assigned players are visible.")
    first, last = int(tracks.frame.min()), int(tracks.frame.max())
    key = hashlib.sha256(json.dumps([first,last,players,Path(source).stat().st_mtime_ns],sort_keys=True).encode()).hexdigest()[:20]
    output = Path(folder)/f"connections_{key}.mp4"
    if output.exists(): return output
    groups = {int(i):g for i,g in selected.groupby("frame")}
    cap = cv2.VideoCapture(str(source))
    try:
        cap.set(cv2.CAP_PROP_POS_FRAMES,first)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            video = Path(tmp)/"spacing.mp4"
            with subprocess.Popen(["ffmpeg","-loglevel","error","-f","rawvideo","-pix_fmt","bgr24","-s","960x540","-r",str(cap.get(cv2.CAP_PROP_FPS)),"-i","-","-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p","-movflags","+faststart",str(video)],stdin=subprocess.PIPE) as proc:
                for idx in range(first,last+1):
                    ok,img=cap.read()
                    if not ok: raise ValueError(f"Missing source frame {idx}")
                    h,w=img.shape[:2]
                    img=cv2.resize(img,(960,540))
                    visible=[]
                    if idx in groups:
                        for r in groups[idx].itertuples():
                            xy=(round((r.x1+r.x2)*480/w),round(r.y2*540/h))
                            visible.append((xy,players[str(r.track_id)],r.track_id))
                    for (a,*_), (b,*_) in itertools.combinations(visible,2):
                        cv2.line(img,a,b,(235,125,225),2,cv2.LINE_AA)
                    for (x,y),player,tid in visible:
                        color=(40,180,255) if player["role"]=="Ball handler" else (250,225,105)
                        cv2.ellipse(img,(x,y),(19,6),0,0,360,color,3,cv2.LINE_AA)
                        label=("#"+player["jersey"] if player["jersey"] else f"T{tid}")+" "+player["role"]
                        for thickness,ink in [(4,(15,15,15)),(1,color)]:
                            cv2.putText(img,label,(max(2,min(x-20,800)),max(18,y+19)),0,.49,ink,thickness,cv2.LINE_AA)
                    proc.stdin.write(img.tobytes())
                proc.stdin.close()
                if proc.wait(): raise ValueError("Connection video encoding failed")
            os.replace(video,output)
    finally: cap.release()
    return output
