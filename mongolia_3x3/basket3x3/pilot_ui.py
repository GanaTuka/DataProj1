"""Explicit Gemini pilot preview and pending initial-event review."""
import json
from pathlib import Path
import streamlit as st
import streamlit.components.v1 as components
from .config import GEMINI_BACKEND
from .backends.gemini import readiness,create_backend
from .pilot import prepare_pilot,run_pilot,pilot_status,reset_failed_pilot
from .initial import proposals,decide
from .video import review_clip,review_player_html


def pilot_panel(store,game,prefix):
    from .match_ui import match_panel
    state=readiness()
    st.subheader('Analyze match')
    for issue in state['issues']:st.warning(issue)
    st.caption(state['note'])
    # Prefer the compatible checkpoint with the most completed clips on a fresh session.
    source=Path(game.get('video_path',''))
    saved=[]
    if source.is_file():
        stat=source.stat()
        for (payload,) in store.db.execute('SELECT payload FROM match_analysis_jobs WHERE game_id=? ORDER BY rowid',(game['id'],)):
            job=json.loads(payload);plan=job['plan']
            if (plan['source']==str(source.resolve())
                and (plan['source_size'],plan['source_mtime_ns'])==(stat.st_size,stat.st_mtime_ns)
                and all(plan[k]==game[k] for k in ('team','opponent','roster'))):saved.append(job)
    if saved:
        job=max(reversed(saved),key=lambda j:sum(t['status']=='completed' for t in j['clips']))
        st.session_state[prefix+'resume_job_id']=job['id']
        plan=job['plan'];completed=sum(t['status']=='completed' for t in job['clips'])
        settings=dict(pilot_fps=float(plan['fps']),pilot_timeout=plan['timeout_s'],batch_length=float(plan['clip_seconds']),
                      batch_overlap=float(plan['overlap_seconds']),batch_extras=plan['extra_limit'])
        st.caption(f"Saved analysis: {completed} clips completed · {plan['fps']:g} fps · {plan['timeout_s']} seconds timeout.")
        restore=st.button('Restore saved analysis settings',key=prefix+'restore_settings')
        for key,value in settings.items():
            if restore or prefix+key not in st.session_state:st.session_state[prefix+key]=value
        if any(st.session_state[prefix+k]!=v for k,v in settings.items()):
            st.warning('Current controls differ from the saved analysis. Restore its settings to resume that checkpoint.')
    choices=list(dict.fromkeys([state['model'] or 'gemini-3.1-flash-lite','gemini-3.1-flash-lite',*[j.get('next_model',j['plan']['model']) for j in saved]]))
    default_model=job.get('next_model',state['model']) if saved else state['model']
    selected_model=st.selectbox('Model for unfinished clips',choices,index=choices.index(default_model) if default_model in choices else 0,key=prefix+'unfinished_model')
    state=readiness(model=selected_model)
    fps=st.number_input('Video sampling (fps)',min_value=.1,max_value=24.,
        value=None if prefix+'pilot_fps' in st.session_state else float(state['settings'].get('GEMINI_VIDEO_FPS',8)),step=1.,key=prefix+'pilot_fps')
    timeout_s=st.selectbox('HTTP timeout (seconds)',[120,300],index=None if prefix+'pilot_timeout' in st.session_state else 0,key=prefix+'pilot_timeout')
    match_panel(store,game,prefix,state,fps,timeout_s)
    with st.expander('Advanced · manual clip analysis'):
        left,right=st.columns(2)
        start=left.number_input('Pilot start: original seconds',0.,float(game['duration_s']),120. if game['duration_s']>=132 else 0.,key=prefix+'pilot_start')
        end=right.number_input('Pilot end: original seconds',0.,float(game['duration_s']),132. if game['duration_s']>=132 else min(12.,float(game['duration_s'])),key=prefix+'pilot_end')
        st.write(f'Video sampling: {fps:g} fps. Full MP4 bytes will be sent; this is not a text-only request. Sampling may miss fast or occluded motion.')
        if st.button('Prepare pilot preview (local only)',disabled=not state['model'] or not Path(game.get('video_path','')).is_file(),key=prefix+'prepare_pilot'):
            try:
                st.session_state[prefix+'pilot_plan']=prepare_pilot(store,game['id'],start,end,state['model'],fps,state['settings'].get('GEMINI_MAX_VIDEO_SECONDS',60),timeout_s=timeout_s,save_as_drafts=True)
            except (ValueError,OSError) as exc:st.error(str(exc))
        plan=st.session_state.get(prefix+'pilot_plan')
        if plan:
            current=plan.get('save_as_drafts',False) and plan['start_s']==start and plan['end_s']==end and plan['model']==state['model'] and plan['video_fps']==fps and plan.get('request_timeout_ms')==timeout_s*1000
            if not current:st.warning('Interval, model, sampling or timeout changed. Prepare a new preview before running.')
            st.write(dict(model=plan['model'],mode=plan['mode'],original_interval_s=[plan['start_s'],plan['end_s']],
                local_clip_interval_s=[0,plan['end_s']-plan['start_s']],media=plan['clip_path'],mime_type='video/mp4',
                size_mb=round(plan['clip_bytes']/1e6,3),sha256=plan['clip_sha256'],effective_video_fps=plan['video_fps'],
                request_timeout_ms=plan.get('request_timeout_ms'),generation_requests=1,retries=0))
            st.caption('Request also includes labeling definitions, selected team/roster, and existing annotations for correction. It does not include your API key in prompts or logs.')
            st.video(plan['clip_path'])
            status=pilot_status(store,plan['request_key'])
            if status:st.info('Pilot submission state: '+status)
            if status=='failed':
                st.warning('A failed/timed-out request may still have been billed. Resetting permits another manual submission; it does not submit now.')
                if st.button('Allow another manual attempt after failure',key=prefix+'reset_pilot'):
                    reset_failed_pilot(store,plan['request_key']);st.rerun()
            if st.button('Run analysis',key=prefix+'run_pilot',disabled=not state['ready'] or not current or status not in (None,'ready'),type='primary'):
                try:
                    with st.spinner('Sending one video generation request to Gemini…'):
                        result=run_pilot(store,plan,create_backend(video_fps=plan['video_fps'],timeout_s=plan['request_timeout_ms']//1000,model=plan['model']))
                    st.session_state[prefix+'pilot_result']=result;st.rerun()
                except (ValueError,OSError) as exc:st.error(str(exc))
        runs=[r for r in store.audit_rows('analysis_runs',game['id']) if r.get('workflow')=='single_request_pilot']
        if runs:
            latest=runs[-1]
            st.write('Last pilot:',latest['status'])
            if latest.get('error'):st.error(latest['error'])
            diagnostics=latest.get('error_diagnostics') or latest.get('provider',{}).get('error_diagnostics')
            if diagnostics:st.json(diagnostics,expanded=True)
            elif latest.get('status')=='failed' and 'returned_response' in latest:
                st.caption('Gemini returned a response, but local validation or storage failed. The response is retained in this audit; no automatic repair request was sent.')
            elif latest.get('status')=='failed':
                st.caption('This older audit did not retain SDK exception details; its original cause cannot be recovered here.')
            with st.expander('Executed call details'):
                st.json(latest.get('executed_call_details') or latest.get('executed_calls',[]),expanded=True)
            if latest.get('drafts'):st.write('Draft save results',latest['drafts'])
            st.json(latest,expanded=False)
            if latest.get('status')=='completed':
                st.success('Analysis saved. Existing annotations were preserved; generated rows remain editable drafts.')
                if latest.get('clip_observations'):st.write(latest['clip_observations'])
    return state


def initial_panel(store,game,prefix):
    from .drafts import save_pending_drafts
    pending=[p for p in proposals(store,game['id']) if p['status']=='pending']
    if pending:
        st.info(f'{len(pending)} existing AI events can be saved locally without calling Gemini.')
        if st.button('Save as drafts',key=prefix+'save_pending_drafts'):
            try:
                st.session_state[prefix+'draft_report']=save_pending_drafts(store,game['id'])
                st.rerun()
            except (ValueError,OSError) as exc:st.error(str(exc))
    if prefix+'draft_report' in st.session_state:st.write('Draft save results',st.session_state[prefix+'draft_report'])
