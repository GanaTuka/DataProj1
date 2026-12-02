"""Generation-specific counts; observation coverage is separate from event recall."""
import json


def summary(db,key):
    run=db.execute('select * from runs where id=?',(key,)).fetchone()
    if not run:raise ValueError('Unknown generation')
    cfg=json.loads(run['config'])
    result={'generation':key,'status':run['status'],'issue':run['issue'],'interval':cfg['interval'],'stages':{},
            'model_calls':0,'input_tokens':0,'output_tokens':0,'accepted':0,'corrected':0,'excluded':0,'unresolved':0,
            'reviewer_only':0,'invalid_passes':0,'primary_candidates':0,'accepted_team_attempts':0,'accepted_team_points':None}
    for stage,payload,sec in db.execute('select stage,payload,elapsed from evidence where run=? order by rowid',(key,)):
        p=json.loads(payload)
        s=result['stages'].setdefault(stage,dict(checkpoints=0,elapsed_s=0,covered_s=0))
        s['checkpoints']+=1;s['elapsed_s']+=sec
        if 'interval' in p and stage!='targeted':s['covered_s']+=p['interval'][1]-p['interval'][0]
        if stage in ('primary','reviewer','targeted'):
            result['model_calls']+=1
            result['input_tokens']+=p.get('input_tokens') or 0
            result['output_tokens']+=p.get('output_tokens') or 0
            result['invalid_passes']+=int('error' in p)
        if stage=='primary':result['primary_candidates']+=len(p.get('events',[]))
        if stage=='verified':
            for e in p['events']:
                result['reviewer_only']+=int(e.get('candidate') is None)
                status=e['status']
                if status in ('auto_accepted','auto_corrected'):
                    result['accepted']+=1
                    result['corrected']+=int(status=='auto_corrected')
                    fields=e['accepted_fields']
                    if fields.get('team')==cfg['registration']['team']:
                        result['accepted_team_attempts']+=1
                        result['accepted_team_points']=(result['accepted_team_points'] or 0)+fields['points']
                elif status in ('excluded','unresolved','rejected'):result[status]=result.get(status,0)+1
    failures = db.execute('select stage,unit,error,elapsed from failures where run=? order by rowid',(key,))
    result['failed_operations'] = [dict(row) for row in failures]
    result['failed_model_calls'] = sum(f['stage'] in ('primary','reviewer','targeted') for f in result['failed_operations'])
    return result
