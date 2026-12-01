"""Reconstruct candidate possessions from explicitly observed control transitions."""
import hashlib
import json
import math

from .passages import append_once
from .video import file_hash

KINDS={'gain_control','end_control','loose_ball','dead_ball','offensive_rebound',
       'release','outcome','cut','replay','free_throw_release'}


def reconstruct(observations, team, opponent, duration):
    by_id={}
    for obs in observations:
        if not isinstance(obs,dict):raise ValueError('Each observation must be an object')
        key=obs.get('id')
        if not isinstance(key,str) or not key.strip() or not isinstance(obs.get('note'),str) or not obs['note'].strip():
            raise ValueError('Every observation needs a stable ID and observable note')
        t=obs.get('time_s')
        if type(t) not in (float,int) or not math.isfinite(t) or not 0<=t<=duration:
            raise ValueError('Invalid original-video evidence timestamp')
        kind=obs.get('kind')
        if kind not in KINDS:raise ValueError('Unsupported transition')
        if kind=='gain_control' and obs.get('team') not in (team,opponent):
            raise ValueError('Control gain needs an observed team')
        if kind in ('release','outcome','free_throw_release') and not isinstance(obs.get('attempt_id'),str):
            raise ValueError('Release and outcome must cite a common attempt identifier')
        if kind=='outcome' and obs.get('result') not in ('made','missed','blocked','unknown'):
            raise ValueError('Unsupported attempt outcome')
        if key in by_id and obs!=by_id[key]:raise ValueError('Conflicting observation ID')
        by_id[key]=obs
    plays=[]
    attempts={}
    unresolved=[]
    current=None
    for obs in sorted(by_id.values(),key=lambda o:o['time_s']):
        t,kind=obs['time_s'],obs['kind']
        if kind=='replay' or obs.get('live_status')=='replay':continue
        if kind=='outcome':
            shot=attempts.get(obs['attempt_id'])
            if not shot:
                unresolved.append(dict(observation=obs['id'],reason='Outcome without associated release'))
            else:
                shot['outcomes'].append(obs)
                known={v['result'] for v in shot['outcomes'] if v['result']!='unknown'}
                shot['result']=next(iter(known)) if len(known)==1 else 'unknown'
                if len(known)>1:unresolved.append(dict(observation=obs['id'],reason='Attempt outcomes disagree'))
            continue
        if kind=='gain_control':
            if current is not None:
                if current['team']==obs['team']:
                    current['evidence'].append(obs['id'])
                    continue
                current.update(end_s=t,ending='opponent_control',complete=True)
                current['evidence'].append(obs['id'])
            current=dict(id=obs['id'],start_s=t,end_s=None,team=obs['team'],complete=False,
                         ending='unknown',attempts=[],evidence=[obs['id']])
            plays.append(current)
            continue
        if current is None:
            unresolved.append(dict(observation=obs['id'],reason='Control start unavailable'))
            continue
        current['evidence'].append(obs['id'])
        if kind=='cut':
            current=None
        elif kind=='end_control':
            current.update(end_s=t,ending=obs.get('ending','unknown'),complete=True)
            current=None
        elif kind in ('release','free_throw_release'):
            aid=obs['attempt_id']
            if aid in attempts:
                unresolved.append(dict(observation=obs['id'],reason='Repeated release ID; inspect sequence'))
                continue
            shot=dict(id=aid,release_s=t,release_observation=obs['id'],result='unknown',outcomes=[],
                      attempt_kind='free_throw' if kind=='free_throw_release' else 'field_goal')
            attempts[aid]=shot
            current['attempts'].append(shot)
        # Loose balls, dead balls and offensive rebounds carry evidence without inventing an end.
    return dict(possessions=plays,unresolved=unresolved)


def import_observations(store,gid,bundle):
    game=store.game(gid)
    if not isinstance(bundle,dict) or bundle.get('version')!=1 or bundle.get('match_id')!=gid:
        raise ValueError('Expected version 1 observations for the selected match')
    if not isinstance(bundle.get('provider'),str) or not bundle['provider'].strip():
        raise ValueError('Source reviewer or provider is required')
    if not isinstance(bundle.get('observations'),list):raise ValueError('Expected a list of observations')
    if file_hash(game['video_path'])!=bundle.get('source_sha256'):raise ValueError('Source fingerprint mismatch')
    result=reconstruct(bundle['observations'],game['team'],game['opponent'],game['duration_s'])
    key=hashlib.sha256(json.dumps(bundle,sort_keys=True,allow_nan=False).encode()).hexdigest()
    append_once(store,gid,dict(workflow='offline_transitions_v1',status='completed',run_id=key,raw=bundle,candidates=result))
    return result
