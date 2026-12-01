"""Optional local OCR of a configured broadcast overlay."""
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from .video import file_hash

# Normalized rectangles from the lower-left graphic in the Poland pilot.
POLAND_LAYOUT = {'team_score':[.215,.918,.247,.953], 'opponent_score':[.218,.871,.25,.907],
                 'game_clock':[.227,.813,.292,.858]}


def read_fields(image, layout):
    import cv2
    height,width=image.shape[:2]
    fields={}
    for field,rect in layout.items():
        if field not in ('team_score','opponent_score','game_clock','shot_clock'):
            raise ValueError('Unknown scoreboard field')
        x,y,u,v=rect
        if not 0<=x<u<=1 or not 0<=y<v<=1:
            raise ValueError('Scoreboard rectangles must be normalized left, top, right, bottom')
        crop=image[int(y*height):int(v*height),int(x*width):int(u*width)]
        if not crop.size: raise ValueError('Empty scoreboard crop')
        gray=cv2.cvtColor(cv2.resize(crop,None,fx=3,fy=3),cv2.COLOR_BGR2GRAY)
        _,binary=cv2.threshold(gray,0,255,cv2.THRESH_BINARY+cv2.THRESH_OTSU)
        if binary.mean()<128: binary=255-binary
        binary=cv2.copyMakeBorder(binary,12,12,12,12,cv2.BORDER_CONSTANT,value=255)
        ok,png=cv2.imencode('.png',binary)
        if not ok: raise ValueError('Failed to encode scoreboard crop')
        read=subprocess.run(['tesseract','stdin','stdout','--psm','7','-l','eng','-c',
            'tessedit_char_whitelist=0123456789:'],input=png.tobytes(),capture_output=True)
        if read.returncode: raise ValueError('Tesseract failed. Check the English traineddata installation.')
        raw=read.stdout.decode().strip()
        pattern=r'\d{1,2}:[0-5]\d' if field=='game_clock' else r'\d{1,2}'
        value=None
        from .review import valid_clock
        if re.fullmatch(pattern,raw) and (field!='game_clock' or valid_clock(raw)) and (field!='shot_clock' or int(raw)<=12):
            value=raw if field=='game_clock' else int(raw)
        fields[field]=dict(raw=raw,value=value)
    return fields


def scoring_candidates(samples,field='team_score'):
    """Two consecutive readings support a plateau; anomalies remain in raw evidence."""
    plateau=previous=None
    evidence=[]
    for sample in samples:
        value=sample['fields'].get(field,{}).get('value')
        if value is not None and value==previous and value!=plateau:
            if plateau is not None:
                delta=value-plateau
                evidence.append(dict(update_seen_s=first,confirmed_read_s=sample['video_s'],
                    before=plateau,after=value,kind='scoring candidate' if delta in (1,2) else 'score correction or OCR conflict'))
            plateau=value
        if value!=previous: first=sample['video_s']
        previous=value
    return evidence


def scan_scoreboard(store,gid,start,end,layout,step=1):
    """Bounded PTS-aligned passage, reusing the original-source hash from camera scan."""
    import cv2
    from .frame_manifest import probe
    from fractions import Fraction
    if not shutil.which('tesseract'): raise ValueError('Install tesseract-ocr and tesseract-ocr-eng for local scoreboard reading')
    game=store.game(gid)
    if not isinstance(layout,dict): raise ValueError("Use a JSON object for scoreboard regions")
    if not 0<=start<end<=game['duration_s'] or end-start>60 or not 1<=step<=8 or not layout:
        raise ValueError('Choose up to 60 seconds of footage, a sampling step of 1–8 seconds and at least one region')
    path=Path(game['video_path'])
    fingerprint=file_hash(path)
    cfg=dict(version=2,source_sha256=fingerprint,interval=[float(start),float(end)],step_s=step,
             layout=layout,engine=subprocess.check_output(['tesseract','--version'],text=True).splitlines()[0])
    key=hashlib.sha256(json.dumps([gid,cfg],sort_keys=True).encode()).hexdigest()
    row=store.db.execute("SELECT payload FROM analysis_runs WHERE game_id=? AND json_extract(payload,'$.run_id')=?",(gid,key)).fetchone()
    if row:return json.loads(row[0])
    begin=time.monotonic()
    samples=[]
    stream=probe(path)
    base=Fraction(stream['time_base'])
    with tempfile.TemporaryDirectory() as folder:
        dest=Path(folder)/'frame.png'
        t=start
        while t<end:
            cmd=['ffmpeg','-nostdin','-y','-v','info','-copyts','-noautorotate','-ss',str(t),'-i',str(path),
                 '-map','0:v:0','-vf','showinfo','-frames:v','1','-threads','1',str(dest)]
            out=subprocess.run(cmd,capture_output=True,text=True,check=True)
            pts=re.search(r'n:\s*0\s+pts:\s*(-?\d+)',out.stderr)
            if not pts or not dest.exists():raise ValueError('Cannot align scoreboard sample to source video')
            seconds=float((int(pts[1])-stream.get('start_pts',0))*base)
            if seconds<end:
                samples.append(dict(video_s=seconds,pts=int(pts[1]),fields=read_fields(cv2.imread(str(dest)),layout)))
            dest.unlink()
            t+=step
    result=dict(workflow='scoreboard_ocr_v1',run_id=key,status='completed',config=cfg,samples=samples,
                team_changes=scoring_candidates(samples),opponent_changes=scoring_candidates(samples,'opponent_score'),
                elapsed_s=time.monotonic()-begin)
    with store.db:
        store.db.execute("""INSERT INTO analysis_runs(game_id,payload) SELECT ?,? WHERE NOT EXISTS
            (SELECT 1 FROM analysis_runs WHERE game_id=? AND json_extract(payload,'$.run_id')=?)""",
            (gid,json.dumps(result),gid,key))
    return result
