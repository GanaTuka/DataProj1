

def eligible(row):
    return row.get('status')!='excluded' and row.get('live_status')!='replay' and not (
        row.get('replay_of') or row.get('duplicate_of') or row.get('waved_off'))


def potential_value(shot):
    if shot.get('attempt_kind')=='free_throw':return 1
    return {'outside_arc':2,'inside_arc':1,'near_basket':1}.get(shot.get('zone'),shot.get('value'))


def awarded(shot):
    if not eligible(shot):return None
    if shot.get('result')=='missed':return 0
    return potential_value(shot) if shot.get('result')=='made' else None


def scoring(play,shots):
    counted={s['id']:s for s in shots if eligible(s) and s['possession_id']==play['id'] and eligible(play)}
    values=[awarded(s) for s in counted.values()]
    known=sum(v for v in values if v is not None) if any(v is not None for v in values) else None
    observed=play.get('points')
    total=observed
    if total is None and play.get('complete') is True and play.get('attempts_complete') is not False and values and None not in values:total=known
    if total is None and play.get('complete') is True and play.get('ending')=='turnover' and not values:total=0
    conflict=observed is not None and known is not None and (known>observed or
        (play.get('attempts_complete') is True and None not in values and observed!=known))
    before,after=play.get('score_before'),play.get('score_after')
    if before is not None and after is not None and observed is not None and after-before!=observed:conflict=True
    if play.get('ending')=='made_basket' and counted and all(s.get('result')=='missed' for s in counted.values()):conflict=True
    return dict(play_points=total if eligible(play) else None,known_points=known,scoring_conflict=conflict)


def quick_values(shot,decision):
    if decision=='Keep current':return {}
    free=decision.startswith('Free throw') or (decision=='Miss' and shot.get('attempt_kind')=='free_throw')
    made=decision in ('Made 1','Made 2','Free throw made')
    value=1 if free or decision=='Made 1' else 2 if decision=='Made 2' else shot.get('value')
    zone=shot.get('zone','unknown')
    if free:zone='unknown'
    elif made:
        zone='outside_arc' if value==2 else (zone if zone in ('near_basket','inside_arc') else 'inside_arc')
    return dict(attempt_kind='free_throw' if free else 'field_goal',result='made' if made else 'missed',
                value=value,zone=zone,shot_type='free_throw' if free else ('unknown' if shot.get('shot_type')=='free_throw' else shot.get('shot_type','unknown')),
                dribble_move='not_applicable' if free else shot.get('dribble_move','unknown'))
