"""Recover attributable observations and save revision-checked table changes."""
from .drafts import parse_drafts
from .review import backup

EDITABLE = {'possession': ('start_s','end_s','primary_action','ending','points','dribble_move','action_sequence','complete'),
            'shot': ('video_s','possession_id','shot_type','dribble_move','result')}


def observations(store,gid):
    grouped={}
    for s in store.suggestions(gid):
        if s['status']=='pending':
            grouped.setdefault((s['kind'],s['id']),{})[s['field']]=s
    return grouped


def retain_fields(store,gid,item,rid,metadata,seen=None):
    count=0
    for field in item['fields']:
        name=field['field_name']
        key=(metadata.get('run_id'),rid,name)
        if seen is not None and key in seen:continue
        try:
            store.add_suggestion(gid,item['kind'],rid,name,field['suggested_value'],
                field['evidence_start_s'],field['evidence_end_s'],metadata.get('backend_version') or 'Saved Gemini response',
                field['observable_evidence'],'AI',dict(field,**metadata),_commit=False)
        except ValueError:
            # An edited possession can exclude the original evidence.
            continue
        if seen is not None:seen.add(key)
        count+=1
    return count


def recover(store,gid):
    game=store.game(gid)
    records={k:{r['id']:r for r in store.records(gid,k)} for k in EDITABLE}
    count=0
    backup(store)
    with store.db:
        store.db.execute('BEGIN IMMEDIATE')
        seen={(s.get('run_id'),s['id'],s['field']) for s in store.suggestions(gid)}
        for run in store.audit_rows('analysis_runs',gid):
            response=run.get('returned_response')
            media=run.get('media',{})
            if not media or run.get('mode')!='initial':continue
            if not response and run.get('provider',{}).get('raw_response'):
                from .backends.gemini import convert_response
                try:response=convert_response(run['provider']['raw_response'],'initial',media['start_s'],media['end_s']-media['start_s'],True)
                except ValueError:continue
            if not response:continue
            items,_=parse_drafts(response,game,media['start_s'],media['end_s'],run.get('categories',{}).get('definitions'))
            aliases={r.get('candidate_id'):r['id'] for r in run.get('drafts',{}).get('reused',[])}
            reused=run.get('drafts',{}).get('reused',[])
            for item in items:
                if item['id'] not in records[item['kind']] and item['id'] not in aliases:
                    # Older reuse logs identify destinations only. Require a matching observed endpoint.
                    row=item['record']
                    matches=[]
                    for link in reused:
                        record=records[item['kind']].get(link['id'])
                        if not record or link['kind']!=item['kind']:continue
                        if item['kind']=='shot':
                            matched=abs(row['video_s']-record['video_s'])<=.35 and record['possession_id']==aliases.get(row['possession_id'],row['possession_id'])
                        else:
                            matched=min(row['end_s'],record['end_s'])>max(row['start_s'],record['start_s']) and any(
                                item['boundaries'][side+'_known'] and abs(row[f]-record[f])<=.35
                                for side,f in [('start','start_s'),('end','end_s')])
                        if matched:matches.append(record['id'])
                    if len(set(matches))==1:aliases[item['id']]=matches[0]
                rid=aliases.get(item['id'],item['id'])
                if rid not in records[item['kind']]:continue
                count+=retain_fields(store,gid,item,rid,{k:run.get(k) for k in ('run_id','backend_version','analysis_timestamp')},seen)
    return count


def batch_save(store,gid,changes,accepted=()):
    if not changes and not accepted:return
    backup(store)
    with store.db:
        store.db.execute('BEGIN IMMEDIATE')
        from .categories import snapshot
        enabled=snapshot(store)['definitions']
        final_records={kind:{r['id']:r for r in store.records(gid,kind)} for kind in EDITABLE}
        writes=[]
        for kind,rid,revision,values in changes:
            if not values.keys()<=set(EDITABLE[kind]):raise ValueError('Unsupported table edit')
            row=final_records[kind].get(rid)
            if row is None:raise ValueError('Record was deleted. Reload results.')
            for field,options in enabled.items():
                if field in values and values[field]!=row.get(field) and values[field] not in options:
                    raise ValueError('Category is disabled. Enable it in Settings to apply this change.')
            updated=dict(row,**values,human_edited=True)
            if row['status']=='verified':updated['status']='draft'
            final_records[kind][rid]=updated
            writes.append((kind,updated,revision))
        for kind,updated,revision in writes:
            store._save_locked(gid,kind,updated,revision,final_records=final_records)
        for seq in accepted:
            cur=store.db.execute("UPDATE suggestions SET status='accepted' WHERE game_id=? AND seq=? AND status='pending'",(gid,seq))
            if cur.rowcount!=1:raise ValueError('Suggestion changed. Reload results.')
            store.db.execute("INSERT INTO suggestion_events(suggestion_seq,payload) VALUES (?,?)",(seq,'{"decision":"accepted_from_results"}'))
