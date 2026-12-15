"""Experimental image-space contest evidence, isolated from accepted events."""
from collections import Counter, defaultdict
from pathlib import Path
import math
import time

import cv2
from filelock import FileLock

from .deep_analysis import save
from .generation import identity
from .video import file_hash

WEIGHTS = Path('yolo11n-pose.pt')
SHA = '869e83fcdffdc7371fa4e34cd8e51c838cc729571d1635e5141e3075e9319dc0'


SMALL = Path('yolo11s-pose.pt')
SMALL_SHA = '1060bda4a27012060eca246f9b2adeea22eabb045a1e58f8d229be29b7ebc2ba'
ROI_SIZE = 320


def regions(image, boxes, sides):
    """Include space above the head for the shooting arm, even on narrow track boxes."""
    h,w = image.shape[:2]
    for box in boxes:
        if box['track_id'] not in sides or box['class'] != 'person':
            continue
        x,y,u,v = box['xyxy']
        size = v-y
        left, top = max(0,int(x-.32*size)),max(0,int(y-.46*size))
        right,bottom = min(w,math.ceil(u+.32*size)),min(h,math.ceil(v+.10*size))
        if right>left and bottom>top:
            yield box, left, top, image[top:bottom,left:right]


def local_pose(model, image, boxes, sides):
    crops = list(regions(image,boxes,sides))
    people = []
    for offset in range(0,len(crops),4):
        batch = crops[offset:offset+4]
        results = model.predict([r[-1] for r in batch],imgsz=ROI_SIZE,verbose=False,rect=False)
        for (target,left,top,crop),result in zip(batch,results):
            if not len(result.boxes):
                continue
            # Compare against all nearby tracks to reject poses belonging to a neighbour.
            for person in match(boxes,sides,result,left,top):
                if person['track']==target['track_id']:
                    person['roi'] = [left,top,left+crop.shape[1],top+crop.shape[0]]
                    people.append(person)
    return people


def window(row, roi=False):
    shot = row['shot']
    if 'free_throw' in (shot['original_type'], shot['original_zone']):
        return [], 'free_throw'
    if shot['uncertain'] and not roi:
        return [], 'timing'
    t = shot['anchor']
    for segment in row['segments']:
        lo, hi = segment['interval']
        if lo <= t < hi:
            if roi:
                frames = [f for i,f in enumerate(segment['frames'])
                          if t-3 <= f['time_s'] <= t+2
                          and (i%3==0 or t-.55 <= f['time_s'] <= t+.95)]
                return frames, segment
            frames = [f for f in segment['frames'] if t - .6 <= f['time_s'] <= t + .9]
            return frames, segment
    return [], 'timing'


def teams(segment, anchor):
    votes = defaultdict(Counter)
    for b in segment['objects']:
        if b['track_id'] is not None and b['class'] == 'person' and abs(b['time_s'] - anchor) <= 1:
            votes[b['track_id']][b['kit_candidate']] += 1
    return {track: side for track, c in votes.items() for side in ('team', 'opponent')
            if c[side] >= max(3, .45 * sum(c.values())) and c[side] >= 3 * (sum(c.values())-c[side]-c['unknown'])}


def iou(a, b):
    x, y, u, v = a
    l, t, r, bottom = b
    common = max(0, min(u,r)-max(x,l)) * max(0, min(v,bottom)-max(y,t))
    return common / max(1, (u-x)*(v-y) + (r-l)*(bottom-t) - common)


def match(boxes, sides, result, left=0, top=0):
    poses = result.keypoints.data.cpu().tolist()
    output = []
    for box, points in zip(result.boxes.xyxy.cpu().tolist(), poses):
        box = [box[0]+left,box[1]+top,box[2]+left,box[3]+top]
        points = [[x+left,y+top,score] for x,y,score in points]
        matches = sorted(((iou(box,b['xyxy']), b['track_id']) for b in boxes
                          if b['track_id'] in sides), reverse=True)
        if not matches or matches[0][0] < .45 or (len(matches)>1 and matches[0][0]-matches[1][0]<.12):
            continue
        track = matches[0][1]
        output.append(dict(track=track, side=sides[track], box=box, joints=points[:11]))
    counts = Counter(p['track'] for p in output)
    return [p for p in output if counts[p['track']] == 1]


def extract(cap, model, row, roi=False):
    frames, segment = window(row, roi)
    if not frames:
        return dict(reason=segment if isinstance(segment,str) else 'timing', frames=[])
    sides = teams(segment, row['shot']['anchor'])
    by_frame = defaultdict(list)
    for box in segment['objects']:
        by_frame[box['frame_index']].append(box)
    cap.set(cv2.CAP_PROP_POS_MSEC, max(0, frames[0]['time_s']-.12)*1000)
    observations = []
    for frame in frames:
        while cap.grab():
            pts = cap.get(cv2.CAP_PROP_POS_MSEC)/1000
            if pts >= frame['time_s']-.001:
                break
        else:
            raise ValueError('Video ended before requested pose frame')
        ok, image = cap.retrieve()
        if not ok or abs(pts-frame['time_s']) > .002:
            raise ValueError(f'Pose timestamp mismatch at {frame["time_s"]}')
        boxes = by_frame[frame['frame_index']]
        if roi:
            local_sides = teams(segment,frame['time_s'])
            people = local_pose(model,image,boxes,local_sides)
        else:
            result = model.predict(image, imgsz=1280, verbose=False)[0]
            people = match(boxes,sides,result)
        observations.append(dict(frame, people=people))
    return dict(anchor=row['shot']['anchor'],segment=segment['interval'], frames=observations)


def path_for(folder, row, roi=False):
    key = identity([3 if roi else 2, SMALL_SHA if roi else SHA, row['shot'], row['segments']])
    return folder / 'pose' / (key + '.json')


def run(folder, job, rows, progress, roi=False):
    weights,sha = (SMALL,SMALL_SHA) if roi else (WEIGHTS,SHA)
    source = job['game']['video_path']
    with FileLock(folder/'pose.lock', timeout=0):
        if file_hash(weights) != sha or file_hash(source) != job['source_sha256']:
            raise ValueError('Pose weights or original video fingerprint mismatch')
        from ultralytics import YOLO
        model = YOLO(weights)
        cap = cv2.VideoCapture(source)
        try:
            for i, row in enumerate(rows):
                path = path_for(folder,row,roi)
                if not path.exists():
                    start = time.monotonic()
                    data = extract(cap,model,row,roi)
                    data.update(elapsed_s=time.monotonic()-start,device=str(model.device),roi=roi)
                    path.parent.mkdir(exist_ok=True)
                    save(path,dict(data, weights=sha, shot=row['shot']['id'], run=job['run'],
                                   source=job['source_sha256'], imgsz=ROI_SIZE if roi else 1280))
                progress(i+1,len(rows))
        finally:
            cap.release()


def height(person):
    return max(1, person['box'][3] - person['box'][1])


def hands(person, level):
    joints = person['joints']
    return [joints[i][:2] for i in (9,10)
            if min(joints[i][2], joints[i-4][2]) >= .45
            and joints[i][1] < joints[i-4][1] - height(person)*level]


def gap(player, defender):
    def feet(person):
        x,y,u,v = person['box']
        return ((x+u)/2,v)
    return math.dist(feet(player),feet(defender))/height(player)


def motion_window(data):
    """Find a sustained wrist lift on one arm within one camera segment."""
    arms = defaultdict(list)
    for index, frame in enumerate(data['frames']):
        for person in frame['people']:
            if person['side'] != 'team':
                continue
            for wrist in (9,10):
                shoulder, elbow, hand = (person['joints'][wrist-k] for k in (4,2,0))
                if min(hand[2],shoulder[2]) < .45:
                    continue
                h = height(person)
                lift = (shoulder[1]-hand[1])/h
                extended = (elbow[2]>=.45 and hand[1]<elbow[1]<shoulder[1]
                            and math.dist(hand[:2],shoulder[:2]) >= .85*(
                                math.dist(hand[:2],elbow[:2])+math.dist(elbow[:2],shoulder[:2])))
                arms[person['track'],wrist].append((frame['time_s'],index,lift,extended))
    proposals = []
    for (track,wrist), samples in arms.items():
        groups = []
        for point in samples:
            if point[2] <= .10:
                continue
            if not groups or point[0]-groups[-1][-1][0] > .15:
                groups.append([])
            groups[-1].append(point)
        for group in groups:
            if len(group)<2:
                continue
            start, end = group[0][0], group[-1][0]
            peak = max(group,key=lambda p:p[2])
            lead = [p[2] for p in samples if start-.4<=p[0]<peak[0]]
            rising = bool(lead and peak[2]-min(lead)>.09)
            extension = any(p[3] for p in group)
            offset = abs(start-data['anchor'])
            if not (rising or extension) or (offset>1 and not (rising and extension)):
                continue
            proposals.append(dict(track=track,wrist=wrist,start=start,end=end,peak=peak[0],
                                  index=group[0][1],samples=len(group),rising=rising,
                                  extension=extension,near=offset<=1))
    if not proposals:
        return None
    nearby = [p for p in proposals if p['near']] or proposals
    if len({p['track'] for p in nearby})>1:
        return None
    # Use temporal support and arm movement, not a probability of scoring.
    return max(nearby,key=lambda p:(p['rising']+p['extension'],p['samples'],
                                    -abs(p['start']-data['anchor'])))


def assess(data):
    if data.get('reason'):
        return dict(label='na' if data['reason']=='free_throw' else 'unknown', reason=data['reason'])
    frames = data['frames']
    motion = None
    if data.get('roi'):
        motion = motion_window(data)
        if motion is None:
            return dict(label='unknown',reason='shooter')
        track, start = motion['track'], motion['index']
    else:
        raised = defaultdict(list)
        for i,f in enumerate(frames):
            for person in f['people']:
                if f['time_s'] >= data['anchor'] - .15 and person['side']=='team' and hands(person,.10):
                    raised[person['track']].append(i)
        candidates = [(track,i) for track,indices in raised.items() for i in indices
                      if i+1 in indices and frames[i+1]['time_s']-frames[i]['time_s'] <= .15]
        if len({t for t,i in candidates}) != 1:
            return dict(label='unknown',reason='shooter')
        track, start = candidates[0]
    evidence = []
    for idx in range(start,len(frames)):
        f = frames[idx]
        if motion:
            if f['time_s'] < motion['peak']-.2:
                continue
            if f['time_s'] > min(motion['end'],motion['peak']+.15):
                break
        elif f['time_s']-frames[start]['time_s'] > .45:
            break
        player = next((p for p in f['people'] if p['track']==track),None)
        if not player or not hands(player,.10):
            continue
        defenders = [p for p in f['people'] if p['side']=='opponent']
        if not defenders or len(defenders)>3:
            continue
        def challenge(d):
            return gap(player,d) <= .95 and any(math.dist(a,b)<.45*height(player)
                for a in hands(player,.10) for b in hands(d,.05))
        d = min(defenders,key=lambda d:(not challenge(d),gap(player,d)))
        distance = gap(player,d)
        previous = []
        later = []
        for other in frames:
            dt = other['time_s']-f['time_s']
            pair = {p['track']:p for p in other['people']}
            if track in pair and d['track'] in pair:
                if -.5 <= dt <= -.18:
                    previous.append(gap(pair[track], pair[d['track']]))
                if .15 <= dt <= .4 and hands(pair[d['track']],.05):
                    later.append(other['time_s'])
        closing = len(previous)>=2 and sum(previous)/len(previous)-distance > .12
        visible = all(d['joints'][i][2]>=.45 for i in (9,10))
        label = 'unknown'
        if challenge(d):
            label = 'contested'
        elif len(defenders)==3 and distance>1.1:
            label = 'open'
        elif visible and not hands(d,.05) and distance <= 1.1 and (closing or distance<.7):
            label = 'light'
        evidence.append(dict(index=idx, time_s=f['time_s'], defender=d['track'], label=label,
                             gap=round(distance,3), closing=closing, raised=bool(hands(d,.05)),
                             later=bool(later), wrists_visible=visible))
    # shortcut: experimental image-space thresholds, recalibrate against independent release labels.
    decision = dict(label='unknown',reason='defender',shooter=track,index=start,evidence=evidence)
    if motion:
        decision['motion'] = motion
        decision['index'] = next(i for i,f in enumerate(frames) if f['time_s']==motion['peak'])
    pairs = list(zip(evidence,evidence[1:]))
    if motion:
        pairs.sort(key=lambda pair:abs((pair[0]['time_s']+pair[1]['time_s'])/2-motion['peak']))
    for a,b in pairs:
        if (a['label']!='unknown' and a['label']==b['label'] and a['defender']==b['defender']
                and b['time_s']-a['time_s']<=.15):
            decision.update(label=a['label'], reason=a['label'],index=a['index'])
            break
    return decision


def source_frame(source, time_s):
    cap = cv2.VideoCapture(source)
    try:
        cap.set(cv2.CAP_PROP_POS_MSEC, time_s*1000)
        ok, image = cap.read()
        if not ok or abs(cap.get(cv2.CAP_PROP_POS_MSEC)/1000-time_s)>.002:
            raise ValueError('Кадрын хугацаа таарахгүй байна.')
    finally:
        cap.release()
    return image


def overlay(source, frame, shooter, defender):
    image = source_frame(source, frame['time_s'])
    for person in frame['people']:
        track = person['track']
        color = (255,195,40) if person['side']=='team' else (40,145,255)
        width = 4 if track in (shooter, defender) else 1
        x,y,u,v = map(int,person['box'])
        cv2.rectangle(image,(x,y),(u,v),color,width)
        cv2.putText(image,f'T{track}',(x,y-6),0,.8,color,2)
        for a,b in [(5,7),(7,9),(6,8),(8,10)]:
            left,right = person['joints'][a],person['joints'][b]
            if min(left[2],right[2])>=.45:
                cv2.line(image,tuple(map(int,left[:2])),tuple(map(int,right[:2])),color,5)
    return image
