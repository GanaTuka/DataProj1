"""Human reference sets with frozen prediction snapshots; no fabricated accuracy."""
import json
from collections import Counter
from .schema import ACTIONS, DRIBBLE_MOVES, SHOT_TYPES, ENDINGS, RESULTS

LABELS=dict(primary_action=ACTIONS,dribble_move=DRIBBLE_MOVES,shot_type=SHOT_TYPES,ending=ENDINGS,result=RESULTS)
CASES=('user-reported scoring correction','clear isolation','clear screen use','screen followed by reset','pull-up','step-back',
       'pull-back without shot','catch-and-shoot','occluded or ambiguous')


def add_reference(store,gid,kind,rid,field,label,case,split,reviewer,start,end,note,suggestion_seq=None,whole_game=True):
    if split not in ('tuning','held_out'):raise ValueError('Choose tuning or held_out')
    if field not in LABELS or label not in LABELS[field]:raise ValueError('Unsupported reference label')
    if case not in CASES:raise ValueError('Choose a reference case')
    row,evidence=store._evidence(gid,kind,rid,field,start,end,reviewer,note)
    pid=rid if kind=='possession' else row['possession_id']
    all_examples=[(g['id'],r) for g in store.games() for r in store.audit_rows('reference_examples',g['id'])]
    for game_id,old in all_examples:
        if game_id==gid and old['split']!=split and (whole_game or old.get('whole_game') or old['possession_id']==pid):
            raise ValueError('Split leakage: keep a whole game (or at least the whole possession) in one split')
    prediction=None
    if suggestion_seq is not None:
        p=next((s for s in store.suggestions(gid) if s['seq']==suggestion_seq and s['kind']==kind and s['id']==rid and s['field']==field),None)
        if p is None or p['source']!='AI' or not p.get('run_id'):raise ValueError('Select a prediction from an executed backend run')
        runs=store.audit_rows('analysis_runs',gid)
        if not any(r.get('run_id')==p['run_id'] and r['status']=='completed' for r in runs):raise ValueError('Prediction run did not complete')
        prediction={k:p.get(k) for k in ('value','seq','run_id','backend_version','analysis_timestamp','pass_number')}
    prior=[r for game_id,r in all_examples if game_id==gid and (r['kind'],r['record_id'],r['field'])==(kind,rid,field)]
    if prior and prediction!=prior[-1]['prediction']:raise ValueError('Reference prediction is frozen; use a new held-out example rather than selecting a prediction after seeing its label')
    payload=dict(kind=kind,record_id=rid,field=field,label=label,case=case,split=split,whole_game=whole_game,
                 possession_id=pid,evidence=evidence,prediction=prediction)
    with store.db:
        store.db.execute('INSERT INTO reference_examples(game_id,kind,id,field,payload) VALUES (?,?,?,?,?)',
                         (gid,kind,rid,field,json.dumps(payload,ensure_ascii=False,allow_nan=False)))


def evaluate(store,split='held_out'):
    if split not in ('tuning','held_out'):raise ValueError('Invalid split')
    latest={}
    for game in store.games():
        for r in store.audit_rows('reference_examples',game['id']):latest[(game['id'],r['kind'],r['record_id'],r['field'])]=dict(r,game_id=game['id'])
    examples=[r for r in latest.values() if r['split']==split]
    result=dict(split=split,reference_count=len(examples),predicted_count=sum(r['prediction'] is not None for r in examples),
                games=sorted({r['game_id'] for r in examples}),fields={},case_counts=dict(Counter(r['case'] for r in examples)),
                warning='No accuracy claims without human references and predictions. Model agreement is not verification. Small samples may be unstable.')
    for field in sorted({r['field'] for r in examples}):
        all_rows=[r for r in examples if r['field']==field];rows=[r for r in all_rows if r['prediction'] is not None]
        matrix=Counter((r['label'],r['prediction']['value'] or 'unknown') for r in rows)
        classes=sorted(set(LABELS[field])|{x for pair in matrix for x in pair})
        per_class=[]
        for label in classes:
            tp=matrix[(label,label)];support=sum(n for (t,p),n in matrix.items() if t==label);predicted=sum(n for (t,p),n in matrix.items() if p==label)
            per_class.append(dict(label=label,support=support,predicted=predicted,true_positive=tp,
                                  precision=tp/predicted if predicted else None,recall=tp/support if support else None))
        unknown=sum(n for (truth,pred),n in matrix.items() if pred=='unknown')
        result['fields'][field]=dict(reference_count=len(all_rows),evaluated_count=len(rows),missing_predictions=len(all_rows)-len(rows),
            unknown_count=unknown,unknown_fraction=unknown/len(rows) if rows else None,
            backend_versions=sorted({r['prediction']['backend_version'] for r in rows}),per_class=per_class,
            confusion_matrix={truth:{pred:matrix[(truth,pred)] for pred in classes} for truth in classes})
    game_splits={}
    for r in latest.values():game_splits.setdefault(r['game_id'],set()).add(r['split'])
    result['whole_game_separated']=all(len(v)==1 for v in game_splits.values())
    result['split_guidance']='Prefer whole-game separation when enough games are labeled. Same-game disjoint possessions are exploratory, not game-generalization evidence.'
    return result


def passage_metrics(passages):
    """Matched ID sets come from passage review, never nearest-time reassignment."""
    references=predictions=missed=duplicates=known=comparable=errors=0
    for passage in passages:
        shots={s['id']:s for s in passage['predictions']}
        predictions+=len(shots)
        known+=sum(s['result'] in ('made','missed') for s in shots.values())
        for ref in passage['reference_attempts']:
            references+=1
            matches=[shots[rid] for rid in ref['matches'] if rid in shots]
            missed+=not matches
            duplicates+=max(0,len(matches)-1)
            if matches and matches[0]['awarded_points'] is not None:
                comparable+=1
                errors+=matches[0]['awarded_points']!=ref['points']
    return dict(passages=len(passages),reference_attempts=references,predicted_attempts=predictions,
                missed=missed,duplicates=duplicates,known_outcomes=known,
                known_outcome_pct=100*known/predictions if predictions else None,
                comparable_attempt_scores=comparable,attempt_score_errors=errors)


def detection_metrics(passages):
    """Evaluate frozen predictions in disjoint, fully labelled passages."""
    from statistics import mean
    intervals={}
    matches=fp=fn=dupes=wrong=team_known=known=0
    errors=[]
    by_result={}
    for p in passages:
        gid=p['match_id']
        a,b=p['interval']
        if not a<b or any(x<b and y>a for x,y in intervals.setdefault(gid,[])):
            raise ValueError('Passages must be positive and disjoint within each match')
        intervals[gid].append((a,b))
        predictions={s['id']:s for s in p['predictions']}
        if len(predictions)!=len(p['predictions']):raise ValueError('Duplicate prediction ID')
        used=set()
        for event in [*predictions.values(),*p['reference_attempts']]:
            if not a<=event['video_s']<b:raise ValueError('Attempt release outside reference passage')
        known+=sum(s.get('result') in ('made','missed') for s in predictions.values())
        for ref in p['reference_attempts']:
            ids=ref['matches']
            if any(i not in predictions or i in used for i in ids) or len(ids)!=len(set(ids)):
                raise ValueError('Each predicted attempt can be assigned to only one reference')
            used.update(ids)
            cls=by_result.setdefault(ref['result'],dict(references=0,detected=0))
            cls['references']+=1
            if not ids:
                fn+=1
                continue
            cls['detected']+=1
            predicted=predictions[ids[0]]
            matches+=1
            dupes+=len(ids)-1
            errors.append(abs(predicted['video_s']-ref['video_s']))
            if ref.get('team') and predicted.get('team') not in (None,'','unknown'):
                team_known+=1
                wrong+=ref['team']!=predicted['team']
        fp+=len(predictions)-len(used)
    fp+=dupes
    n=matches+fp
    return dict(passages=len(passages),true_positive=matches,false_positive=fp,false_negative=fn,
                precision=matches/n if n else None,recall=matches/(matches+fn) if matches+fn else None,
                f1=2*matches/(2*matches+fp+fn) if 2*matches+fp+fn else None,duplicates=dupes,
                duplicate_rate=dupes/n if n else None,wrong_team=wrong,comparable_team=team_known,
                wrong_team_rate=wrong/team_known if team_known else None,known_outcomes=known,predictions=n,
                mean_absolute_release_error_s=mean(errors) if errors else None,by_reference_result=by_result)
