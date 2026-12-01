"""Play identity, counted attempts and transactional review edits."""
from collections import defaultdict
from .review import backup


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


def export_rows(store,gid):
    ids={rid:f'Play {seq:04d}' for rid,seq in store.db.execute(
        "SELECT id,MIN(seq) FROM history WHERE game_id=? AND kind='possession' GROUP BY id",(gid,))}
    ps=store.records(gid,'possession');shots=store.records(gid,'shot')
    grouped=defaultdict(list)
    for s in shots:
        s.update(play_id=ids.get(s['possession_id'],s['possession_id']),attempt_id=s['id'],
                 attempt_kind=s.get('attempt_kind','field_goal'),potential_value=potential_value(s),awarded_points=awarded(s))
        grouped[s['possession_id']].append(s)
    for p in ps:p.update(play_id=ids.get(p['id'],p['id']),**scoring(p,grouped[p['id']]))
    return ps,shots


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


def commit_edits(store,gid,updates,source='Human · play review'):
    backup(store)
    undo=[]
    with store.db:
        store.db.execute('BEGIN IMMEDIATE')
        for kind,old,changes in updates:
            if not changes:continue
            old={k:v for k,v in old.items() if k not in ('play_id','attempt_id','potential_value','play_points','known_points','scoring_conflict')}
            new=dict(old,**changes)
            new.update(human_edited=True,label_source=source)
            if new['status']=='verified':new['status']='draft'
            revision=store._save_locked(gid,kind,new,old['revision'])
            undo.append((kind,old,revision))
    return undo


def undo_edits(store,gid,undo):
    backup(store)
    with store.db:
        store.db.execute('BEGIN IMMEDIATE')
        for kind,old,rev in undo:
            if old['revision']==0:store._delete_draft_locked(gid,kind,old['id'],rev)
            else:store._save_locked(gid,kind,old,rev)


def repair_poland(store):
    gid='MGL_VS_POL_WOMEN_2025_SEMIFINAL'
    ps={p['id']:p for p in store.records(gid,'possession')}
    shots={s['id']:s for s in store.records(gid,'shot')}
    free,lay='ai_p_a8b4ba098fe6ca356a4a','ai_p_bb9315c6bbeefbb561eb'
    ft,fg,dup='ai_s_056c36efd795b8c64005','ai_s_232fc885f2d891e436ee','ai_s_c1be5bc2560843584ede'
    tag='User report · Poland 191.50 and 210.00'
    updates=[]
    from .initial import skeleton
    for sid,pid,release in [(ft,free,193.),(fg,lay,211.75)]:
        if sid not in shots:
            if any(s['possession_id']==pid and s['id']!=dup for s in shots.values()):
                raise ValueError('An existing attempt needs identity review before repair')
            shots[sid]=dict(skeleton('shot',sid,release,parent=pid),revision=0)
    for rid,expected,changes in [
        (free,(191.5,195),dict(points=None,ending='unknown',complete=None,primary_action='unknown',action_sequence='')),
        (lay,(210,213.75),dict(points=None,primary_action='unknown',action_sequence='')),
        (ft,free,dict(**quick_values(shots[ft],'Free throw missed'),jersey_number='13',player='#13',release_interval=[192.75,193.25])),
        (fg,lay,dict(result='made',shot_type='layup',value=1,attempt_kind='field_goal',player='unknown',zone='near_basket',release_interval=[211.5,212.25])),
        (dup,lay,dict(status='excluded',duplicate_of=fg))]:
        if rid==dup and rid not in shots:continue
        kind='possession' if rid in ps else 'shot'
        old=(ps if kind=='possession' else shots)[rid]
        if old.get('label_source')==tag:
            if rid==ft and old['revision']==2 and old.get('jersey_number')=='13' and old['player']=='unknown':
                updates.append((kind,old,{'player':'#13'}))
            continue
        if old['revision'] not in (0,1) or (old.get('possession_id') if kind=='shot' else (old['start_s'],old['end_s']))!=expected:
            raise ValueError('Poland record changed. Review the repair before applying.')
        updates.append((kind,old,changes))
    return commit_edits(store,gid,updates,tag) if updates else []
