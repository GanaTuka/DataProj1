import hashlib
import json
from pathlib import Path

import pandas as pd
import streamlit as st

from .categories import DEFINITIONS, save_categories, snapshot
from .result_review import EDITABLE, batch_save, recover, observations
from .schema import ENDINGS, RESULTS, primary_action
from .video import review_clip


def category_settings(store):
    st.subheader('Label categories')
    st.caption('Changes apply to future requests. Saved observations retain their original labels.')
    overrides={(f,l):(d,bool(e)) for f,l,d,e in store.db.execute('SELECT * FROM label_categories')}
    rows=[]
    for field,labels in DEFINITIONS.items():
        for label,definition in labels.items():
            description,enabled=overrides.get((field,label),(definition,True))
            rows.append(dict(field=field,label=label,description=description,enabled=enabled))
    edited=st.data_editor(rows,disabled=['field','label'],hide_index=True,key='category_editor',width='stretch')
    if st.button('Save label categories'):
        try:save_categories(store,edited)
        except ValueError as exc:st.error(str(exc))
        else:
            st.session_state['notice']='Label categories saved'
            st.rerun()


def results_panel(store,game,possessions,shots):
    gid=game['id']
    if not possessions:return
    if st.button('Recover saved suggestions',key='recover_'+gid,help='Read saved Gemini responses locally. Zero requests.'):
        n=recover(store,gid)
        st.session_state['recovered_'+gid]=store.db.execute('SELECT MAX(seq) FROM analysis_runs WHERE game_id=?',(gid,)).fetchone()[0]
        st.success(f'{n} additional field observations recovered locally.')
    pending=observations(store,gid)
    defs=snapshot(store)['definitions']
    actions=st.multiselect('Filter results by possession tactic',sorted(set(defs['primary_action'])|{primary_action(r) for r in possessions}),key='actionfilter_'+gid)
    byid={p['id']:p for p in possessions}
    originals={}
    rows=[]
    linked={}
    for shot in sorted(shots,key=lambda r:r['video_s']):
        linked.setdefault(shot['possession_id'],[]).append(shot)
    for p in sorted(possessions,key=lambda r:r['start_s']):
        if actions and primary_action(p) not in actions:continue
        for kind,r in [('possession',p),*(('shot',s) for s in linked.get(p['id'],[]))]:
            rid=r['id']
            suggestions=pending.get((kind,rid),{})
            item=dict(select=False,kind=kind,id=rid,parent=p['id'],start_s=p['start_s'],end_s=p['end_s'],
                      **{k:r.get(k) for k in ('video_s','ending','points','shot_type','dribble_move','result')})
            item['primary_action']=primary_action(r) if kind=='possession' else None
            for field in ('primary_action','ending','dribble_move','shot_type','result'):
                s=suggestions.get(field)
                item['AI '+field]=s.get('candidate_label',s['value']) if s else None
            item['possession_id']=r.get('possession_id')
            item['complete']=r.get('complete')
            item['action_sequence']=r.get('action_sequence')
            item['AI observations']=' · '.join(f"{f}: {s.get('candidate_label',s['value'])}" for f,s in suggestions.items())
            item['moves']=json.dumps(r['dribble_sequence'],ensure_ascii=False) if r.get('dribble_sequence') else ''
            item['comment']=r.get('ai_comment') or r.get('notes','')
            item['uncertainty']=' '.join(dict.fromkeys(s['uncertainty_reason'] for s in suggestions.values() if s.get('uncertainty_reason')))
            field='primary_action' if kind=='possession' else 'shot_type'
            if not item['uncertainty'] and item[field]=='unknown' and suggestions.get(field,{}).get('value') in (None,'unknown'):
                item['uncertainty']=('Gemini returned unknown' if field in suggestions or field in r.get('ai_reported_fields',[]) else 'No attributable model label')
            missing=[]
            for label in (('primary_action','ending','dribble_move') if kind=='possession' else ('shot_type','result','dribble_move')):
                if item.get(label) in (None,'','unknown'):
                    observation=suggestions.get(label)
                    if observation and observation['value'] not in (None,'','unknown'):continue
                    if label not in suggestions and label not in r.get('ai_reported_fields',[]):
                        missing.append(label+' omitted or unavailable')
                    elif not observation or not observation.get('uncertainty_reason'):
                        missing.append(label+' explicitly unknown')
            if missing:item['uncertainty']=' · '.join(filter(None,[item['uncertainty'],', '.join(missing)]))
            if p.get('complete') is False:item['uncertainty']+=' · Incomplete possession boundary'
            item['status']=r['status'].title()+(' · edited' if r.get('human_edited') else (' · '+r.get('annotator','AI draft') if r.get('ai_generated') else ''))
            rows.append(item)
            originals[kind,rid]=(item,r)
    if not rows:return
    st.caption('Each shot follows its possession. Select rows to apply evidence-backed suggestions or request wider video context.')
    cols={}
    for f,labels in {**defs,'ending':ENDINGS,'result':RESULTS}.items():
        cols[f]=st.column_config.SelectboxColumn(options=list(dict.fromkeys([*labels,*[r[f] for r in rows if r.get(f)]])))
    cols['complete']=st.column_config.SelectboxColumn(options=[True,False])
    cols['possession_id']=st.column_config.SelectboxColumn(options=list(byid))
    fields=set().union(*EDITABLE.values())
    signature=hashlib.sha256(repr([(k,r['revision']) for k,(_,r) in originals.items()]+[s['seq'] for ss in pending.values() for s in ss.values()]).encode()).hexdigest()[:12]
    frame=pd.DataFrame(rows)
    for f in ('points','start_s','end_s','video_s'):frame[f]=pd.to_numeric(frame[f])
    edited=st.data_editor(frame,disabled=[k for k in frame if k not in fields|{'select'}],
        column_order=['select','kind','start_s','end_s','video_s','primary_action','AI primary_action','shot_type','AI shot_type',
                      'dribble_move','AI dribble_move','moves','ending','AI ending','points','comment','uncertainty','status',
                      'result','AI result','complete','action_sequence','possession_id','AI observations','id'],
        column_config=cols,key='results_'+gid+signature,hide_index=True,width='stretch')
    selected=[];changes=[];accepted=[];invalid=[]
    left,right=st.columns(2)
    save=left.button('Save table edits',key='batch_'+gid)
    apply=right.button('Apply selected suggestions',key='apply_'+gid)
    for row in edited.to_dict('records'):
        kind,rid=row['kind'],row['id']
        original,record=originals[kind,rid]
        if row['select']:selected.append(row['parent'])
        values={}
        if save:
            for f in fields-set(EDITABLE[kind]):
                val=None if pd.isna(row[f]) else row[f]
                if val!=original.get(f):invalid.append(f'{f} belongs to a different event type ({rid}).')
        for f in EDITABLE[kind]:
            value=None if pd.isna(row[f]) else row[f]
            if save and value!=original[f]:values[f]=value
            suggestion=pending.get((kind,rid),{}).get(f)
            if apply and row['select'] and suggestion and suggestion['value'] not in (None,'','unknown') and not suggestion.get('uncertainty_reason') and not suggestion.get('disagreement'):
                values[f]=suggestion['value']
                accepted.append(suggestion['seq'])
        if values:changes.append((kind,rid,record['revision'],values))
    if save or apply:
        if invalid:
            st.error(invalid[0]);return
        try:batch_save(store,gid,changes,accepted)
        except ValueError as exc:st.error(str(exc))
        else:
            st.session_state['notice']=f'Saved {len(changes)} event rows.'
            st.rerun()
    ids=list(dict.fromkeys(r['parent'] for r in rows))
    key='watch_'+gid
    if st.session_state.get(key) not in ids:st.session_state[key]=None
    selection_key='last_table_selection_'+gid
    previous=st.session_state.get(selection_key,[])
    added=[rid for rid in selected if rid not in previous]
    if added:st.session_state[key]=added[-1]
    st.session_state[selection_key]=selected
    def step(direction,uncertain=False):
        current=st.session_state[key]
        i=ids.index(current) if current in ids else (-1 if direction==1 else 0)
        for distance in range(1,len(ids)+1):
            target=ids[(i+direction*distance)%len(ids)]
            if not uncertain or any(r['uncertainty'] for r in rows if r['parent']==target):
                st.session_state[key]=target
                break
    for col,(label,direction,uncertain) in zip(st.columns(3),[('Previous event',-1,False),('Next event',1,False),('Next uncertain event',1,True)]):
        col.button(label,on_click=step,args=(direction,uncertain),key=label+gid)
    target=st.selectbox('Watch possession and linked shots',ids,index=None,key=key,
        format_func=lambda rid:f"{byid[rid]['start_s']:g}–{byid[rid]['end_s']:g} s · {primary_action(byid[rid])}")
    if target:
        p=byid[target]
        if Path(game.get('video_path','')).is_file():
            try:st.video(str(review_clip(game['video_path'],max(0,p['start_s']-3),min(game['duration_s'],p['end_s']+3))))
            except (ValueError,OSError) as exc:st.error(str(exc))
        for r in rows:
            if r['parent']==target:
                st.write(f"{r['kind'].title()} · {r['status']}",r['comment'])
                if r['AI observations']:st.caption(r['AI observations'])
                if r['uncertainty']:st.caption(r['uncertainty'])
        with st.expander('All pending evidence for this possession and its shots'):
            ids={r['id'] for r in rows if r['parent']==target}
            evidence=[{k:s.get(k) for k in ('id','field','candidate_label','value','evidence_start_s','evidence_end_s','observable_evidence','uncertainty_reason','backend_version')}
                      for s in store.suggestions(gid) if s['id'] in ids and s['status']=='pending']
            if evidence:
                for entry in evidence:
                    for f in ('candidate_label','value'):
                        if entry[f] is not None:entry[f]=str(entry[f])
                st.dataframe(evidence,hide_index=True,width='stretch')
    with st.expander('Improve incomplete results'):
        improve_panel(store,game,byid,list(dict.fromkeys(selected)),rows)


def improve_panel(store,game,byid,selected,rows):
    from .backends.gemini import readiness,create_backend
    from .pilot import prepare_pilot,run_pilot,pilot_status,reset_failed_pilot
    gid=game['id'];prefix='review_'+gid+'_'
    latest=store.db.execute('SELECT MAX(seq) FROM analysis_runs WHERE game_id=?',(gid,)).fetchone()[0]
    if latest is not None and latest!=st.session_state.get('recovered_'+gid):
        if st.button('Prepare improvement plan locally',key='improveplan_'+gid):
            count=recover(store,gid)
            st.session_state['recovered_'+gid]=latest
            st.session_state['notice']=f'Recovered {count} additional observations. The improvement plan is ready.'
            st.rerun()
        st.caption('Check saved responses for usable labels before budgeting new requests.')
        return
    model=st.session_state.get(prefix+'unfinished_model')
    state=readiness(model=model)
    fps=st.session_state.get(prefix+'pilot_fps',4.)
    timeout=st.session_state.get(prefix+'pilot_timeout',300)
    budget=st.number_input('Maximum new requests this pass',1,25,3,key='improvebudget_'+gid)
    targets=selected or list(dict.fromkeys(r['parent'] for r in rows if r['uncertainty']))
    tasks=[];cached=0;oversize=0
    config=snapshot(store)
    source=Path(game.get('video_path') or '')
    if not source.is_file():st.info('Register the source video for targeted analysis.');return
    stat=source.stat()
    shot_versions={}
    for shot in store.records(gid,'shot'):
        shot_versions.setdefault(shot['possession_id'],[]).append((shot['id'],shot['revision']))
    for rid in targets:
        p=byid[rid];a=max(0,p['start_s']-10);b=min(game['duration_s'],p['end_s']+10)
        if b-a>state['settings'].get('GEMINI_MAX_VIDEO_SECONDS',60):oversize+=1;continue
        identity=[gid,rid,a,b,str(source.resolve()),stat.st_size,stat.st_mtime_ns,p['revision'],model,fps,config['version'],
                  shot_versions.get(rid,[])]
        key=hashlib.sha256(json.dumps(identity).encode()).hexdigest()
        status=pilot_status(store,key)
        if status=='completed':cached+=1
        elif status!='running' and len(tasks)<budget:tasks.append((rid,a,b,key))
    st.write(f'{len(tasks)} new requests · {cached} completed results reused · {oversize} exceed the clip limit')
    if tasks:st.caption('Original video seconds · '+', '.join(f'{a:g}–{b:g}' for _,a,b,_ in tasks))
    if st.button('Run targeted analysis',disabled=not tasks or not state['ready'],key='improve_'+gid):
        try:
            backend=create_backend(video_fps=fps,timeout_s=timeout,model=model)
            for rid,a,b,key in tasks:
                plan=prepare_pilot(store,gid,a,b,model,fps,backend.max_video_seconds,timeout_s=timeout)
                plan.update(request_key=key,target_id=rid)
                if pilot_status(store,key)=='failed':reset_failed_pilot(store,key)
                run_pilot(store,plan,backend)
            st.session_state['notice']='Targeted observations saved beside the original labels.'
            st.rerun()
        except (ValueError,OSError) as exc:st.error(str(exc))
