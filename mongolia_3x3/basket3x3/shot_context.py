"""Manually budgeted checks for one linked release crossing a request boundary."""
import hashlib
import json
from pathlib import Path
from .categories import snapshot
from .pilot import prepare_pilot,run_pilot,pilot_status,reset_failed_pilot


def intervals(shot,duration,budget,limit):
    lo,hi=shot.get('release_interval') or [shot['video_s']]*2
    result=[]
    for i in range(budget):
        a=max(0,lo-3);b=min(duration,hi+6*(i+1))
        if b-a>limit or [a,b] in result:break
        result.append([a,b])
    return result


def context_panel(store,game,p,shot):
    import streamlit as st
    from .backends.gemini import readiness,create_backend
    from .result_review import recover
    gid=game['id'];sid=shot['id'];prefix='review_'+gid+'_'
    with st.expander('Check shot location and outcome'):
        if st.button('Find saved shot evidence',key='search_'+sid):
            recover(store,gid);st.success('Checked saved responses locally.')
        needed={k for k in ('zone','result') if shot.get(k)=='unknown' and (k!='zone' or shot.get('attempt_kind')!='free_throw')}
        def covered():
            return {s['field'] for s in store.suggestions(gid) if s['id']==sid and s['status']=='pending' and s['value'] not in (None,'unknown') and not s.get('uncertainty_reason') and not s.get('disagreement')}
        cached=[s for s in store.suggestions(gid) if s['id']==sid and s['field'] in ('result','zone') and s['status']=='pending' and s['value']!='unknown' and not s.get('uncertainty_reason')]
        if cached:
            for s in cached[-4:]:st.caption(f"Saved {s['field']}: {s['value']} · {s['observable_evidence']}")
            if needed<=covered():
                st.info('A saved outcome is available. Watch the play and use Shot correction.');return
        model=st.session_state.get(prefix+'unfinished_model')
        state=readiness(model=model)
        model=state['model'];fps=st.session_state.get(prefix+'pilot_fps',4);timeout=st.session_state.get(prefix+'pilot_timeout',300)
        budget=st.number_input('Maximum outcome requests',1,4,1,key='cap_'+sid)
        tasks=[];done=0
        path=Path(game.get('video_path') or '')
        if not path.is_file():st.info('Source footage unavailable.');return
        stat=path.stat()
        audits={r.get('request_key'):r for r in store.audit_rows('analysis_runs',gid) if r.get('attempt_id')==sid and r.get('status')=='completed'}
        for a,b in intervals(shot,game['duration_s'],budget,state['settings'].get('GEMINI_MAX_VIDEO_SECONDS',60)):
            key=hashlib.sha256(json.dumps(['outcome-v1',gid,sid,shot['video_s'],shot.get('release_interval'),str(path),stat.st_size,stat.st_mtime_ns,a,b,model,fps,snapshot(store)['version']]).encode()).hexdigest()
            status=pilot_status(store,key)
            if status=='completed':
                done+=1
                terminal=audits.get(key,{}).get('returned_response',{}).get('context_status')
                if terminal in ('resolved','broadcast_cut','next_control_visible'):
                    st.caption('Saved context: '+terminal.replace('_',' '));break
            else:tasks.append((a,b,key))
        st.caption(f'{done} cached intervals · up to {len(tasks)} new requests · {fps:g} fps · {timeout} seconds')
        st.write(', '.join(f'{a:g}–{b:g} s' for a,b,_ in tasks))
        if st.button('Analyze shot context',key='context_'+sid,disabled=not tasks or not state['ready']):
            try:
                recover(store,gid)
                if needed<=covered():
                    st.rerun()
                backend=create_backend(video_fps=fps,timeout_s=timeout,model=model)
                for a,b,key in tasks:
                    plan=prepare_pilot(store,gid,a,b,model,fps,backend.max_video_seconds,timeout_s=timeout)
                    plan.update(target_id=p['id'],attempt_id=sid,request_key=key)
                    if pilot_status(store,key)=='failed':reset_failed_pilot(store,key)
                    audit=run_pilot(store,plan,backend)
                    terminal=audit.get('returned_response',{}).get('context_status')
                    if terminal in ('resolved','broadcast_cut','next_control_visible') or needed<=covered():break
                st.rerun()
            except (ValueError,OSError) as exc:st.error(str(exc))
