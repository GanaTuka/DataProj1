"""Local, shot-scoped observations. Results never enter the verified event stream."""
from collections import Counter
import base64
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np
from filelock import FileLock

from .generation import identity, records
from .tracking import Detector
from .video import file_hash
from .vision_provider import api, iter_frames, model_info

OUTPUT_LIMIT = 128
ROOT = Path('outputs/autonomous/deep')
TASKS = {
    'mechanics': 'Find the release. Pull-up requires dribble then gather and shot. Use catch_and_shoot only with a visible catch and no dribble before the shot. If buildup is unclear use unknown. Judge zone from feet before takeoff relative to arc.',
    'pressure': 'Classify pressure at release. Contested needs a close defender challenging the shot, light means approaching without direct challenge, open requires visible space. Occlusion means unknown.',
    'tactic': 'Identify the action creating the final advantage. Screen requires a teammate obstructing the defender and attacker using it. Isolation requires a visible individual attack without a creating screen. Proximity alone proves neither.',
}
OPTIONS = {
    'mechanics': ['catch_and_shoot', 'pull_up', 'layup', 'floater', 'free_throw', 'other'],
    'pressure': ['contested', 'light', 'open'],
    'tactic': ['isolation', 'on_ball_screen', 'off_ball_screen', 'handoff', 'cut',
               'pick_and_roll', 'pick_and_pop', 'drive_and_kick', 'post_up', 'other'],
}
ZONES = ['near', 'inside', 'outside', 'free_throw', 'unknown']


def plan(db, run):
    from .shot_chart_ui import report_attempts

    cfg = json.loads(db.execute('SELECT config FROM runs WHERE id=?', (run,)).fetchone()[0])
    accepted = [d for block in records(db, run, 'verified') for d in block['events']
                if d['status'] in ('auto_accepted', 'auto_corrected')]
    shots = []
    left, right = cfg['interval']
    for row in report_attempts(cfg, accepted):
        if row['result'] != 'made':
            continue
        lo = row.get('evidence_start', row['start'])
        hi = row.get('evidence_end', row.get('end', row['start']))
        anchor = row.get('position_frame_s', (lo + hi) / 2)
        shots.append(dict(id=row['id'], source=row['source'], points=row.get('points'),
                          original_type=row['type'], original_zone=row['zone'],
                          lead_start=max(left, anchor - 8),
                          anchor=anchor, uncertain='position_frame_s' not in row and hi > lo,
                          interval=[max(left, min(lo, anchor - 3)), min(right, max(hi, anchor + 6))]))
    return cfg, shots


def coverage(shots, *, tactics=False):
    seconds = 0
    end = 0
    for a, b in sorted((s['lead_start'] if tactics else s['interval'][0], s['interval'][1]) for s in shots):
        seconds += max(0, b - max(a, end))
        end = max(b, end)
    return seconds


def sample(cap, shot, task, retry):
    a, b = shot['interval']
    t = shot['anchor']
    if task == 'tactic':
        lo = shot['lead_start'] if retry else max(shot['lead_start'], t - 5)
        hi = b if shot['uncertain'] else min(b, t + .5)
        hz = 4
    elif shot['uncertain']:
        lo, hi, hz = a, b, 8
    else:
        lo = max(a, t - (1 if task == 'pressure' else 2))
        hi = min(b, t + 1)
        hz = 50 if retry else (25 if task == 'pressure' else 16)
    # Stream dense samples and retain only the selected panels in memory.
    count = max(1, math.ceil((hi - lo) * hz))
    indices = set(np.linspace(0, count - 1, min(6, count), dtype=int))
    if task != 'tactic' and not shot['uncertain']:
        center = round((t - lo) * count / (hi - lo))
        step = 1 if retry else max(1, round(hz * .2))
        indices = {0, count // 4, center - step, center, center + step, count - 1}
    # Match by presentation time even when the native FPS is below the requested rate.
    phase = .75 if retry else .25
    targets = [lo + (i + phase) * (hi - lo) / count for i in indices if 0 <= i < count]
    nearest = {}
    for meta, image in iter_frames(cap, lo, hi, count, phase):
        for target in targets:
            distance = abs(meta['time_s'] - target)
            if target not in nearest or distance < nearest[target][0]:
                nearest[target] = distance, meta, image
    frames = {m['frame_index']: (m, img) for _, m, img in nearest.values()}
    selected = []
    for meta, image in sorted(frames.values(), key=lambda pair: pair[0]['time_s']):
        if retry and task != 'tactic':
            image = image[image.shape[0] // 5:]
        tile = cv2.resize(image, (512, round(512 * image.shape[0] / image.shape[1])),
                          interpolation=cv2.INTER_AREA)
        cv2.putText(tile, str(len(selected) + 1), (8, 32), 0, 1, (0, 255, 255), 2)
        selected.append((meta, tile))
    if len(selected) < 2:
        raise ValueError('Insufficient distinct frames in selected interval')
    tiles = [tile for _, tile in selected]
    if len(tiles) % 2:
        tiles.append(np.zeros_like(tiles[0]))
    sheet = np.vstack([np.hstack(tiles[i:i+2]) for i in range(0, len(tiles), 2)])
    ok, jpeg = cv2.imencode('.jpg', sheet)
    if not ok:
        raise ValueError('Cannot encode evidence')
    return [m for m, _ in selected], base64.b64encode(jpeg).decode()


def classify(model, game, task, panels, image):
    choices = OPTIONS[task] + ['unknown']
    fields = {'label': {'type': 'string', 'enum': choices},
              'first': {'type': 'integer', 'enum': list(range(len(panels) + 1))},
              'last': {'type': 'integer', 'enum': list(range(len(panels) + 1))}}
    if task == 'mechanics':
        fields['zone'] = {'type': 'string', 'enum': ZONES}
    schema = dict(type='object', properties=fields, required=list(fields), additionalProperties=False)
    prompt = (f"Numbered panels in time order. Focus on {game['team']} against {game['opponent']}. "
              f"Jerseys: {game.get('kit_colors')}. {TASKS[task]} "
              "Return one label and first/last supporting panel numbers. "
              "Use unknown and 0 for absent evidence. No explanations.")
    reply = api('chat', dict(model=model, messages=[dict(role='user', content=prompt, images=[image])],
                             stream=False, format=schema, options=dict(temperature=0, num_predict=OUTPUT_LIMIT),
                             **({'think': False} if 'qwen3' in model else {})), timeout=300)
    if not isinstance(reply, dict) or not isinstance(reply.get('message'), dict):
        raise ValueError('Invalid response from local model')
    raw = reply['message'].get('content', '')
    result = dict(task=task, frames=panels, raw=raw, prompt=prompt, label='unknown',
                  stop=reply.get('done_reason'), output_tokens=reply.get('eval_count'),
                  input_tokens=reply.get('prompt_eval_count'), duration_ns=reply.get('total_duration'))
    try:
        if result['stop'] != 'stop':
            raise ValueError('Incomplete response: ' + str(result['stop']))
        data = json.loads(raw)
        if not isinstance(data, dict) or set(data) != set(fields):
            raise ValueError('Invalid fields')
        for key, spec in fields.items():
            if data[key] not in spec['enum'] or (spec['type'] == 'integer' and type(data[key]) is not int):
                raise ValueError('Invalid ' + key)
        if data['label'] != 'unknown' or data.get('zone', 'unknown') != 'unknown':
            if not 1 <= data['first'] <= data['last'] <= len(panels):
                raise ValueError('Missing evidence frames')
            if (task == 'tactic' or data['label'] in ('pull_up', 'catch_and_shoot')) and data['first'] == data['last']:
                raise ValueError('Action requires a sequence')
            result['evidence_s'] = [panels[data[key]-1]['time_s'] for key in ('first', 'last')]
        result.update(data)
    except (ValueError, TypeError) as exc:
        result['error'] = str(exc)
    return result


def save(path, data):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False))
    temp.replace(path)


def conflicts(shot, call):
    if call['task'] != 'mechanics':
        return False
    return any(shot.get(original, 'unknown') not in ('unknown', call.get(key))
               and call.get(key, 'unknown') != 'unknown'
               for original, key in [('original_type', 'label'), ('original_zone', 'zone')])


def needs_check(shot, call):
    return call['label'] == 'unknown' or call.get('zone') == 'unknown' or conflicts(shot, call)


def analyze_shot(cap, job, shot, path, state):
    calls = state['calls']
    for task in job['tasks']:
        if task not in calls:
            panels, image = sample(cap, shot, task, False)
            calls[task] = classify(job['model'], job['game'], task, panels, image)
            save(path, state)
    for task in job['tasks']:
        if 'extra' in calls:
            break
        if needs_check(shot, calls[task]):
            panels, image = sample(cap, shot, task, True)
            calls['extra'] = classify(job['model'], job['game'], task, panels, image)
            save(path, state)
            break


def execute(folder):
    job = json.loads((folder / 'plan.json').read_text())
    game = job['game']
    source = game['video_path']
    if file_hash(source) != job['source_sha256']:
        raise ValueError('Original video fingerprint changed')
    if job['tasks'] and model_info(job['model'])['digest'] != job['digest']:
        raise ValueError('Model digest changed')
    detector = Detector(job['detector_sha256'])
    cap = cv2.VideoCapture(source, cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 2])
    try:
        if not cap.isOpened():
            raise ValueError('Cannot open original video')
        from .movement import SOURCE, court_projection
        project = court_projection(cap) if job['tracking'] and job['source_sha256'] == SOURCE else None
        for shot in job['shots']:
            path = folder / (identity(shot['id']) + '.json')
            state = json.loads(path.read_text()) if path.exists() else dict(shot=shot, calls={})
            if state.get('done'):
                continue
            if (folder / 'pause').exists():
                return
            analyze_shot(cap, job, shot, path, state)
            if job['tracking']:
                a, b = shot['interval']
                edges = [a, *sorted({t for t in job['cuts'] if a < t < b}), b]
                for index, (lo, hi) in enumerate(zip(edges, edges[1:])):
                    if len(state.setdefault('segments', [])) > index:
                        continue
                    segment = detector.segment(cap, lo, hi, game, hz=25, project=project)
                    # Discard isolated shirt matches without assigning an athlete identity.
                    votes = Counter(box['track_id'] for box in segment['objects']
                                    if box['kit_candidate'] == 'team' and box['track_id'] is not None)
                    for box in segment['objects']:
                        if votes[box['track_id']] < 3:
                            box.pop('court_xy', None)
                    state['segments'].append(segment)
                    save(path, state)
            state['done'] = True
            save(path, state)
    finally:
        cap.release()


if __name__ == '__main__':
    folder = Path(sys.argv[1])
    with FileLock(folder / 'worker.lock', timeout=0):
        error = folder / 'error.txt'
        error.unlink(missing_ok=True)
        try:
            execute(folder)
        except Exception as exc:
            error.write_text(str(exc))
            raise
