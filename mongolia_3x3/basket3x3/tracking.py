"""One model per worker, one temporary track namespace per camera segment."""
import math
import time
from pathlib import Path
import cv2
from .video import file_hash
from .vision_provider import iter_frames
from .jerseys import COLORS,kit_on_court


class Detector:
    def __init__(self,sha256):
        self.sha256=sha256
        self.model=None

    def segment(self,cap,start,end,game,hz=.5,imgsz=960):
        if self.model is None:
            path=Path('yolo11n.pt')
            if not self.sha256 or not path.is_file() or file_hash(path)!=self.sha256:
                raise ValueError('Matching local detector weights unavailable')
            from ultralytics import YOLO
            self.model=YOLO(path)
        begin=time.monotonic()
        for tracker in getattr(getattr(self.model,'predictor',None),'trackers',[]):
            tracker.reset()
        observations=[];sampled=[]
        timings=dict(inference_ms=0.,preprocess_ms=0.,postprocess_ms=0.)
        samples=iter_frames(cap,start,end,max(1,math.ceil((end-start)*hz)))
        timings['decode_s']=0.
        while True:
            decode_start=time.monotonic()
            sample=next(samples,None)
            timings['decode_s']+=time.monotonic()-decode_start
            if sample is None:break
            meta,img=sample
            sampled.append(meta)
            result=self.model.track(img,classes=[0,32],imgsz=imgsz,conf=.2,verbose=False,persist=True,tracker='bytetrack.yaml')[0]
            for part in ('inference','preprocess','postprocess'):
                timings[part+'_ms']+=float(result.speed.get(part,0))
            hsv=cv2.cvtColor(img,cv2.COLOR_BGR2HSV)
            for box in result.boxes:
                xyxy=box.xyxy[0].tolist()
                category=result.names[int(box.cls.item())]
                kits=[side for side,color in game.get('kit_colors',{}).items() if color in COLORS and
                      category=='person' and kit_on_court(hsv,xyxy,color)]
                observations.append(dict(meta,**{'class':category},xyxy=xyxy,kit_candidate=kits[0] if len(kits)==1 else 'unknown',
                                    detector_score=float(box.conf.item()),track_id=int(box.id.item()) if box.id is not None else None))
        return dict(interval=[start,end],frames=sampled,objects=observations,timings=timings,wall_s=time.monotonic()-begin,
                    model_sha256=self.sha256,segment=start,imgsz=imgsz,sampling_hz=hz)
