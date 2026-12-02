"""Conservative field-level scoring admission; all timestamps are original seconds."""
from .scoreboard import scoring_candidates


def resolve(blocks, timelines, targets, registration):
    readings=sorted([s for block in timelines for s in block['samples']],key=lambda s:s['video_s'])
    changes={k:scoring_candidates(readings,k) for k in ('team_score','opponent_score')}
    pool=[dict(d,source_interval=b['interval']) for b in blocks for d in b['decisions']]
    supports={}
    for i,d in enumerate(pool):
        p=d['candidate'] or d['review']
        d['accepted_fields']={}
        if d['status']=='excluded':continue
        v=d['review']
        if not d['candidate'] or not v:continue
        if p['kind'] not in ('release','free_throw_release'):continue
        if v['team']!=p['team'] or p['team']=='unknown' or not p['live']==v['live']=='live':continue
        readings_for_attempt=[v]
        for key in d.get('reanalysis',[]):
            readings_for_attempt.extend(e for e in targets.get(key,{}).get('events',[]) if e['kind']==p['kind']
                and e['team']==p['team'] and e['live']=='live' and abs(e['time_s']-p['time_s'])<=.8)
        made=[e for e in readings_for_attempt if e['outcome']=='made' and e['outcome_s'] is not None]
        if not made or not d['nearby_ball_detections']:continue
        if any(e['outcome'] in ('missed','blocked') for e in readings_for_attempt):continue
        if p['outcome'] in ('missed','blocked'):continue
        # Known value requires observable mechanics plus a matching independent score transition.
        val=1 if p['kind']=='free_throw_release' else made[0]['value']
        if val not in (1,2) or any(e['value'] not in (val,0) for e in [p,*made]):continue
        side=p['team']+'_score'
        compatible=[c for c in changes[side] if c['kind']=='scoring candidate' and c['after']-c['before']==val
                    and all(0<=c['update_seen_s']-e['outcome_s']<=5 for e in made)]
        if len(compatible)==1:
            c=compatible[0]
            rivals=[r for j,r in enumerate(pool) if j!=i and r['status']!='excluded' and
                    (r['candidate'] or r['review'])['kind'] in ('release','free_throw_release') and
                    (r['candidate'] or r['review'])['team'] in (p['team'],'unknown') and
                    0<=c['update_seen_s']-(r['candidate'] or r['review'])['time_s']<=8]
            if not rivals:
                supports.setdefault((side,c['update_seen_s']),[]).append((d,c,val))
    for candidates in supports.values():
        if len(candidates)!=1:continue
        d,c,val=candidates[0];p=d['candidate']
        d.update(status='auto_corrected' if p['outcome']=='unknown' else 'auto_accepted',
                 reason='Blind live-release correspondence, ball detection and a unique compatible OCR plateau',
                 accepted_fields=dict(kind=p['kind'],team=registration[p['team']],result='made',points=val),
                 scoreboard_evidence=c)
    return pool,changes
