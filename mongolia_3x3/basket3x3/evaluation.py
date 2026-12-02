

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
    confusion={}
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
            if ref['result'] in ('made','missed','blocked'):
                counts=confusion.setdefault(ref['result'],{})
                label=predicted.get('result') or 'unknown'
                counts[label]=counts.get(label,0)+1
            if ref.get('team') and predicted.get('team') not in (None,'','unknown'):
                team_known+=1
                wrong+=ref['team']!=predicted['team']
        fp+=len(predictions)-len(used)
    fp+=dupes
    n=matches+fp
    classified=sum(sum(row.values()) for row in confusion.values())
    correct=sum(row.get(label,0) for label,row in confusion.items())
    return dict(passages=len(passages),true_positive=matches,false_positive=fp,false_negative=fn,
                outcome_confusion=confusion,comparable_outcomes=classified,
                outcome_accuracy=correct/classified if classified else None,
                precision=matches/n if n else None,recall=matches/(matches+fn) if matches+fn else None,
                f1=2*matches/(2*matches+fp+fn) if 2*matches+fp+fn else None,duplicates=dupes,
                duplicate_rate=dupes/n if n else None,wrong_team=wrong,comparable_team=team_known,
                wrong_team_rate=wrong/team_known if team_known else None,known_outcomes=known,predictions=n,
                mean_absolute_release_error_s=mean(errors) if errors else None,by_reference_result=by_result)
