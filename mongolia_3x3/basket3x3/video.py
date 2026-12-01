"""Local video utilities. OpenCV is imported only when needed."""
import math
from pathlib import Path


def file_hash(path):
    import hashlib
    path=Path(path)
    before=path.stat()
    digest=hashlib.sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda:source.read(1024*1024),b''):
            digest.update(chunk)
    after=path.stat()
    if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):
        raise ValueError('Video changed during fingerprinting')
    return digest.hexdigest()


def inspect_video(path):
    import cv2
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise ValueError(f"Video not found: {path}")
    cap = cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened():
            raise ValueError("Cannot open video; try an H.264 MP4")
        fps = cap.get(cv2.CAP_PROP_FPS)
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if not math.isfinite(fps) or fps <= 0 or frames <= 0:
            raise ValueError("Cannot determine video duration/fps")
        return dict(path=str(path), fps=fps, frames=frames, duration_s=frames/fps,
                    width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
                    height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
    finally:
        cap.release()


def frame_at(path, seconds):
    import cv2
    cap = cv2.VideoCapture(str(path))
    try:
        cap.set(cv2.CAP_PROP_POS_MSEC, seconds*1000)
        ok, frame = cap.read()
        if not ok:
            raise ValueError("Cannot decode this frame")
        return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    finally:
        cap.release()


def review_bounds(possession, duration_s, context=3):
    return max(0., possession['start_s']-context), min(duration_s, possession['end_s']+context)


def review_clip(path, start_s, end_s, cache_dir='outputs/review_clips'):
    """Decode continuously from the original; cache only the selected bounded interval."""
    import hashlib
    import subprocess
    import tempfile
    source=Path(path).resolve();stat=source.stat()
    if end_s<=start_s:raise ValueError('Empty review interval')
    key=hashlib.sha256(f'{source}:{stat.st_mtime_ns}:{stat.st_size}:{start_s}:{end_s}:v1'.encode()).hexdigest()
    out=Path(cache_dir);out.mkdir(parents=True,exist_ok=True)
    dest=out/f'{key}.mp4'
    if dest.is_file() and dest.stat().st_size:return dest
    with tempfile.TemporaryDirectory(dir=out) as temp:
        tmp=Path(temp)/'clip.mp4'
        try:
            subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-ss',str(start_s),'-i',str(source),'-t',str(end_s-start_s),
                '-map','0:v:0','-map','0:a?','-vf','scale=960:-2','-c:v','libx264','-preset','veryfast','-crf','22',
                '-c:a','aac','-movflags','+faststart','-threads','2','-y',str(tmp)],check=True,capture_output=True,timeout=180)
        except FileNotFoundError as e:raise ValueError('Install FFmpeg to enable bounded continuous playback') from e
        except (subprocess.CalledProcessError,subprocess.TimeoutExpired) as e:raise ValueError('Cannot extract review clip; check video codec and FFmpeg') from e
        tmp.replace(dest)
    return dest


def review_player_html(clip, start_s, end_s, fps):
    """Native browser controls plus slow playback, original-file time, and frame seeks."""
    import base64
    payload=base64.b64encode(Path(clip).read_bytes()).decode('ascii')
    return '''<style>body{font:15px sans-serif;color:#ddd;background:#111}video{width:100%;max-height:450px}button,select{padding:8px;margin:5px}output{display:block;padding:8px}</style>
<video id="v" controls preload="metadata"><source type="video/mp4" src="data:video/mp4;base64,'''+payload+'''"></video>
<div><button id="prev">◀ One frame</button><button id="next">One frame ▶</button>
<label>Speed <select id="speed"><option>0.25</option><option>0.5</option><option>0.75</option><option selected>1</option></select>×</label>
<button id="restart">Replay context</button></div><output id="time"></output>
<script>
const v=document.getElementById('v'), fps='''+str(float(fps))+''', origin='''+str(float(start_s))+''', ending='''+str(float(end_s))+''';
function show(){document.getElementById('time').textContent='Original file: '+(origin+v.currentTime).toFixed(3)+' s | context '+origin.toFixed(3)+'–'+ending.toFixed(3)+' s';}
function step(d){v.pause();v.currentTime=Math.min(Math.max(0,v.currentTime+d/fps),Math.max(0,v.duration-1/fps));show();}
document.getElementById('prev').onclick=()=>step(-1);document.getElementById('next').onclick=()=>step(1);
document.getElementById('speed').onchange=e=>v.playbackRate=Number(e.target.value);
document.getElementById('restart').onclick=()=>{v.currentTime=0;v.play();};v.ontimeupdate=show;v.onloadedmetadata=show;
</script>'''


def frame_index(path, index):
    import cv2
    cap=cv2.VideoCapture(str(path))
    try:
        cap.set(cv2.CAP_PROP_POS_FRAMES,int(index))
        ok,frame=cap.read()
        if not ok:raise ValueError('Cannot decode original frame')
        return cv2.cvtColor(frame,cv2.COLOR_BGR2RGB)
    finally:cap.release()
