"""Read-only joins of observations to existing canonical attempts."""
from .plays import eligible, awarded


def reconcile_scores(events, possessions, shots, team):
    parents={p['id']:p for p in possessions}
    attempts={s['id']:s for s in shots}
    result=[]
    for event in events:
        pid,aid=event.get('possession_id'),event.get('attempt_id')
        shot=attempts.get(aid)
        p=parents.get(pid)
        values=dict(scoreboard_s=event['scoreboard_s'],points=event['points'],
                    possession_id=pid,attempt_id=aid,source='offline film review')
        if shot is None or p is None:
            issue='Scoring observation needs an event link'
        elif shot['possession_id']!=pid:
            issue='Attempt belongs to another play'
        elif not eligible(p) or not eligible(shot):
            issue='Score links to an excluded or replay event'
        elif p.get('team') not in (None,'','unknown',team):
            issue='Score links to the opponent'
        elif awarded(shot) is None:
            issue='Attempt points unresolved'
        elif awarded(shot)!=event['points']:
            issue='Film score and attempt points disagree'
        else:
            issue=None
        result.append(dict(values,issue=issue))
    return result


def match_score_updates(changes, film_events, delay_s=6):
    """Link only unique, ordered, same-score transitions to an existing film observation."""
    result=[]
    for change in changes:
        compatible=[e for e in film_events if change['kind']=='scoring candidate'
                    and (e['score_before'],e['score_after'])==(change['before'],change['after'])
                    and abs(e['scoreboard_s']-change['update_seen_s'])<=delay_s]
        entry=dict(change)
        if len(compatible)==1:
            event=compatible[0]
            entry.update(attempt_id=event.get('attempt_id'),possession_id=event.get('possession_id'),
                         evidence_interval=[event['evidence_start_s'],event['evidence_end_s']],
                         film_scoreboard_s=event['scoreboard_s'])
        result.append(entry)
    return result


def attempt_evidence(shot, observations):
    """Gather complementary, explicitly linked observations without modifying the attempt."""
    fields={}
    for row in observations:
        if (row.get('kind'),row.get('id'))!=('shot',shot['id']):continue
        name=row['field']
        fields.setdefault(name,[]).append(dict(value=row['value'],source=row.get('backend_version') or row.get('source'),
            start_s=row.get('evidence_start_s'),end_s=row.get('evidence_end_s'),comment=row.get('observable_evidence'),
            run_id=row.get('run_id'),status=row.get('status')))
    results=[]
    for name,items in fields.items():
        supported={str(item['value']) for item in items if item['value'] not in (None,'','unknown')}
        current=shot.get(name)
        if current not in (None,'','unknown'):supported.add(str(current))
        results.append(dict(field=name,current=current,disagreement=len(supported)>1,observations=items))
    return results
