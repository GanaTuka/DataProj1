"""Run-scoped tracks on evidence-backed camera intervals; cache completed segments."""
import hashlib
import json
from pathlib import Path
from .video import file_hash
from importlib.metadata import version

from .tracking import track


def run_batch(game, candidates, source_sha256, model='yolo11n.pt', device='auto', root='outputs/tracking', progress=None):
    from filelock import FileLock
    import torch
    path=Path(game['video_path'])
    if file_hash(path)!=source_sha256:
        raise ValueError('Source differs from the camera scan. Scan the current original first.')
    weights=Path(model)
    if not weights.is_file(): raise ValueError('Choose existing local YOLO weights')
    config=dict(version=1,source_sha256=source_sha256,model_sha256=hashlib.sha256(weights.read_bytes()).hexdigest(),
                ultralytics=version('ultralytics'),imgsz=640,device=('0' if torch.cuda.is_available() else 'cpu') if device=='auto' else device)
    folder=Path(root)/hashlib.sha256(game['id'].encode()).hexdigest()[:20]
    folder.mkdir(parents=True,exist_ok=True)
    results=[]
    for i,item in enumerate(candidates):
        a,b=item['start_s'],item['end_s']
        key=hashlib.sha256(json.dumps([config,a,b],sort_keys=True).encode()).hexdigest()
        index=folder/(key+'.json')
        with FileLock(str(index)+'.lock',timeout=1):
            result=json.loads(index.read_text()) if index.exists() else {}
            run=folder/result.get('run','')
            if result.get('status')!='complete' or not (run/'tracks.csv').is_file() or not (run/'tracking.mp4').is_file():
                try:
                    run=Path(track(path,folder,a,b-a,model,config['device'],config['imgsz']))
                    result=dict(status='complete',run=run.name)
                except Exception as exc:
                    result=dict(status='failed',error=str(exc))
                result.update(config=config,start_s=a,end_s=b)
            parents=set(result.get('possession_ids',[]))
            if item.get('possession_id'):
                parents.add(item['possession_id'])
            result['possession_ids']=sorted(parents)
            if not index.exists() or json.loads(index.read_text())!=result:
                temp=index.with_suffix('.tmp')
                temp.write_text(json.dumps(result))
                temp.replace(index)
            results.append(dict(result,possession_id=item['possession_id']))
        if progress:progress(i+1,len(candidates))
    return results
