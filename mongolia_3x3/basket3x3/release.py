"""Local ball observations around a tracked raised wrist. No accepted event writes."""
import math

import cv2
from filelock import FileLock

from .deep_analysis import save
from .generation import identity
from .pose_pressure import hands, height
from .video import file_hash


def focus(data, decision):
    track = decision.get('shooter')
    if track is None:
        return []
    frames = data['frames']
    motion = decision.get('motion')
    start = motion['start'] if motion else data['anchor']-.15
    end = motion['end'] if motion else math.inf
    return [(frame, person) for frame in frames for person in frame['people']
            if person['track'] == track and person['side']=='team'
            and start <= frame['time_s'] <= end and hands(person,.10)]


def cache(folder, pose, detector, decision=None):
    key = [6, detector, pose]
    if pose.get('roi'):
        key.extend([2,decision['motion']])
    return folder/'release'/(identity(key) + '.json')


def detect(cap, pose, decision):
    arm = focus(pose, decision)
    motion = decision.get('motion')
    if motion:
        frame, person = min(arm,key=lambda pair:abs(pair[0]['time_s']-motion['peak']))
    else:
        frame, person = arm[0]
    start = frame['time_s']
    h = height(person)
    if motion:
        cx, y = person['joints'][motion['wrist']][:2]
    else:
        cx, y = hands(person,.10)[0]
    left, top = max(0,int(cx-.65*h)), max(0,int(y-.85*h))
    right, bottom = int(cx+.65*h), int(y+.35*h)
    cap.set(cv2.CAP_PROP_POS_MSEC, max(0,start-.35)*1000)
    found = []
    masks = []
    first = max(start-.2, pose['segment'][0])
    last = min(start+.6, pose['segment'][1])
    while cap.grab():
        pts = cap.get(cv2.CAP_PROP_POS_MSEC)/1000
        if pts < first-.0001:
            continue
        if pts >= last:
            break
        ok, image = cap.retrieve()
        if not ok:
            raise ValueError('Missing release frame')
        index = int(cap.get(cv2.CAP_PROP_POS_FRAMES))-1
        hsv = cv2.cvtColor(image[top:bottom,left:right],cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv,(14,75,70),(36,255,255))
        mask = cv2.morphologyEx(mask,cv2.MORPH_CLOSE,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(5,5)))
        masks.append(mask)
        balls = []
        for contour in cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[0]:
            (x,y),radius = cv2.minEnclosingCircle(contour)
            if .025*h < radius < .11*h and cv2.contourArea(contour) > .28*math.pi*radius**2:
                balls.append(dict(x=round(x+left),y=round(y+top),r=round(radius,1)))
        found.append(dict(time_s=pts,frame_index=index,balls=balls))
    if not found or found[-1]['time_s'] < last-.1:
        raise ValueError('Incomplete release interval')
    # Reject persistent yellow signs at the same pixel site on both sides of the frame.
    for i, frame in enumerate(found):
        for ball in frame['balls']:
            x,y = ball['x']-left,ball['y']-top
            radius = max(2,round(ball['r']*.6))
            patch = (slice(max(0,y-radius),y+radius), slice(max(0,x-radius),x+radius))
            fixed = [masks[k][patch].mean() for k in (i-3,i+3) if 0<=k<len(masks)]
            ball['persistent'] = len(fixed)==2 and float(min(fixed))>.35*255
    return dict(shot=pose['shot'],source=pose['source'],run=pose['run'],track=person['track'],
                crop=[left,top,right,bottom],frames=found)


def run(folder,job,pending,progress):
    source = job['game']['video_path']
    with FileLock(folder/'release.lock',timeout=0):
        if file_hash(source)!=job['source_sha256']:
            raise ValueError('Source fingerprint mismatch')
        cap = cv2.VideoCapture(source)
        try:
            for i,(path,pose,decision) in enumerate(pending,1):
                if not path.exists():
                    result = detect(cap,pose,decision)
                    path.parent.mkdir(exist_ok=True)
                    save(path,dict(result,method='yellow-motion-v1'))
                progress(i,len(pending))
        finally:
            cap.release()


def estimate(pose, decision, observation):
    """Bracket a possible release using three measured positions, never extrapolated points."""
    arm = focus(pose, decision)
    if (not arm or observation['track'] != decision['shooter']
            or any(observation[k] != pose[k] for k in ('shot','run','source'))):
        return None
    motion = decision.get('motion')
    scale = height(min(arm,key=lambda pair:abs(pair[0]['time_s']-motion['peak']))[1] if motion else arm[0][1])
    wrists = {f['frame_index']: hands(p,.10) for f,p in arm}
    points = [dict(b, time_s=f['time_s'],frame_index=f['frame_index'])
              for f in observation['frames'] for b in f['balls'] if not b.get('persistent')]

    def near(point, positions):
        return min(math.dist((point['x'],point['y']),w) for w in positions)

    def rising(a,b):
        dt = b['time_s']-a['time_s']
        return (0 < dt <= .125 and .5 < a['r']/b['r'] < 2
                and .4*scale*dt < a['y']-b['y'] < 6*scale*dt
                and abs(a['x']-b['x']) < 4*scale*dt)

    def turns(a,b,c):
        if not motion:
            return abs((b['x']-a['x'])/(a['y']-b['y']) -
                       (c['x']-b['x'])/(b['y']-c['y'])) > .85
        first = math.atan2(b['x']-a['x'],a['y']-b['y'])
        second = math.atan2(c['x']-b['x'],b['y']-c['y'])
        return abs(second-first) > math.radians(40)

    paths = []
    for a in points:
        if motion and (a['r'] < .035*scale or not motion['peak']-.22 <= a['time_s'] <= motion['peak']+.12):
            continue
        hand = wrists.get(a['frame_index'])
        if not hand or near(a,hand) > a['r']+.055*scale:
            continue
        for b in points:
            if not rising(a,b):
                continue
            for c in points:
                if not rising(b,c) or c['time_s']-a['time_s'] > (.25 if motion else .205):
                    continue
                if (a['y']-c['y'] < .19*scale or near(c,hand)<.23*scale
                        or turns(a,b,c)):
                    continue
                if motion and max(a['r'],b['r'],c['r'])>2*min(a['r'],b['r'],c['r']):
                    continue
                end = wrists.get(c['frame_index'])
                if end and near(c,end) < c['r']+.10*scale:
                    continue
                paths.append(dict(points=[a,b,c], wrist_at_end=bool(end)))
    if not paths:
        return None
    earliest = paths[0]['points'][0]['time_s']
    latest = paths[-1]['points'][0]
    if latest['time_s']-earliest > .16:
        # Two possible starts must belong to one continuous observed ascent.
        if not motion or not any(
            p['points'][0]['time_s']==earliest and
            any(abs(q['time_s']-latest['time_s'])<=.041
                and math.hypot(q['x']-latest['x'],q['y']-latest['y'])<.12*scale
                for q in p['points'][1:]) for p in paths):
            return None
    return max(paths,key=lambda path:(path['wrist_at_end'],path['points'][0]['time_s']))
