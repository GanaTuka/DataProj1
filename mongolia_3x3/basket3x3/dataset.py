"""Source-aligned detector proposals. Split groups must identify the underlying match."""
import json
import tempfile
from pathlib import Path
import cv2
from .video import file_hash
from .generation import records,identity


def export_yolo(db,run,group,destination):
    if not group.strip():raise ValueError('Supply a shared match group for all broadcasts of this fixture')
    dest=Path(destination)
    if dest.exists():raise ValueError('Choose a new output directory')
    row=db.execute('select match_id,config from runs where id=?',(run,)).fetchone()
    if not row:raise ValueError('Unknown generation')
    gid,cfg=row[0],json.loads(row[1]);path=cfg['registration']['video_path']
    if file_hash(path)!=cfg['source_sha256']:raise ValueError('Source fingerprint mismatch')
    blocks=records(db,run,'objects')
    if not blocks:raise ValueError('No detector evidence in this generation')
    group=group.strip()
    with db:
        db.execute('BEGIN IMMEDIATE')
        for key in (gid,cfg['source_sha256']):
            db.execute('INSERT OR IGNORE INTO split_groups VALUES(?,?)',(key,group))
            if db.execute('SELECT name FROM split_groups WHERE source=?',(key,)).fetchone()[0]!=group:raise ValueError('Conflicting split group')
    bucket=int(identity(group)[:8],16)%10
    split='test' if bucket==0 else 'val' if bucket==1 else 'train'
    dest.parent.mkdir(parents=True,exist_ok=True)
    cap=cv2.VideoCapture(path)
    try:
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            root=Path(tmp)/'bundle';images=root/'images'/split;labels=root/'labels'/split
            images.mkdir(parents=True);labels.mkdir(parents=True)
            with (root/'manifest.jsonl').open('w') as out:
                for block in blocks:
                    for f in block['frames']:
                        idx=f['frame_index'];cap.set(cv2.CAP_PROP_POS_FRAMES,idx);ok,img=cap.read()
                        if not ok or abs(cap.get(cv2.CAP_PROP_POS_MSEC)/1000-f['time_s'])>.005:raise ValueError('Source frame alignment failed')
                        h,w=img.shape[:2];stem=str(idx)
                        if not cv2.imwrite(str(images/(stem+'.jpg')),img):raise ValueError('Frame write failed')
                        boxes=[o for o in block['objects'] if o['frame_index']==idx]
                        if boxes:
                            with (labels/(stem+'.txt')).open('w') as file:
                                for box in boxes:
                                    x,y,u,v=box['xyxy'];cls={'person':0,'sports ball':1}[box['class']]
                                    file.write(f'{cls} {(x+u)/(2*w):.8f} {(y+v)/(2*h):.8f} {(u-x)/w:.8f} {(v-y)/h:.8f}\n')
                        print(json.dumps(dict(f,match=gid,group=group,split=split,source_sha256=cfg['source_sha256'],generation=run,
                            segment=block['segment'],model_sha256=block['model_sha256'],size=[w,h],boxes=boxes,
                            status='pseudo_labeled' if boxes else 'unlabeled')),file=out)
            # Unlabeled images must never be consumed as YOLO negatives.
            with (root/(split+'.txt')).open('w') as f:
                for label in sorted(labels.glob('*.txt')):print('./images/'+split+'/'+label.stem+'.jpg',file=f)
            (root/'classes.txt').write_text('person\nsports ball\n')
            root.rename(dest)
    finally:cap.release()
    return str(dest)
