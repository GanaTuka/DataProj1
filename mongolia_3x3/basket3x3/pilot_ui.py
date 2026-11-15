"""Explicit Gemini pilot preview and pending initial-event review."""
from pathlib import Path
import streamlit as st
import streamlit.components.v1 as components
from .config import GEMINI_BACKEND
from .backends.gemini import readiness,create_backend
from .pilot import prepare_pilot,run_pilot,pilot_status,reset_failed_pilot
from .initial import proposals,decide
from .video import review_clip,review_player_html


def pilot_panel(store,game,prefix):
    state=readiness()
    with st.expander('Gemini pilot — preview before sending',expanded=not store.records(game['id'],'possession')):
        st.caption('Gemini Developer API · one generation request · retries disabled · no automatic second pass')
        st.write('Backend:',GEMINI_BACKEND)
        st.write('Configured model:',state['model'] or 'not selected')
        for issue in state['issues']:st.warning(issue)
        st.caption(state['note'])
        st.markdown('[API-key setup](https://aistudio.google.com/apikey) · [Current models](https://ai.google.dev/gemini-api/docs/models) · [Pricing](https://ai.google.dev/gemini-api/docs/pricing)')
        st.caption('Configure your key locally in .env or an environment variable; this dashboard has no key input. A paid project may incur usage charges. Local readiness checks make no API calls.')
        left,right=st.columns(2)
        start=left.number_input('Pilot start: original seconds',0.,float(game['duration_s']),120. if game['duration_s']>=132 else 0.,key=prefix+'pilot_start')
        end=right.number_input('Pilot end: original seconds',0.,float(game['duration_s']),132. if game['duration_s']>=132 else min(12.,float(game['duration_s'])),key=prefix+'pilot_end')
        fps=st.number_input('Pilot video sampling (fps)',min_value=.1,max_value=24.,
            value=float(state['settings'].get('GEMINI_VIDEO_FPS',8)),step=1.,key=prefix+'pilot_fps',
            help='Use 4 or 8 fps, or another rate within the allowed range. This overrides the environment default for this pilot only.')
        timeout_s=st.selectbox('Pilot HTTP timeout (seconds)',[120,300],index=0,key=prefix+'pilot_timeout')
        st.write(f'Video sampling: {fps:g} fps. Full MP4 bytes will be sent; this is not a text-only request. Sampling may miss fast or occluded motion.')
        if st.button('Prepare pilot preview (local only)',disabled=not state['model'] or not Path(game.get('video_path','')).is_file(),key=prefix+'prepare_pilot'):
            try:
                st.session_state[prefix+'pilot_plan']=prepare_pilot(store,game['id'],start,end,state['model'],fps,state['settings'].get('GEMINI_MAX_VIDEO_SECONDS',60),timeout_s=timeout_s)
            except (ValueError,OSError) as exc:st.error(str(exc))
        plan=st.session_state.get(prefix+'pilot_plan')
        if plan:
            current=plan['start_s']==start and plan['end_s']==end and plan['model']==state['model'] and plan['video_fps']==fps and plan.get('request_timeout_ms')==timeout_s*1000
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
            if st.button('Run pilot',key=prefix+'run_pilot',disabled=not state['ready'] or not current or status not in (None,'ready'),type='primary'):
                try:
                    with st.spinner('Sending one video generation request to Gemini…'):
                        result=run_pilot(store,plan,create_backend(video_fps=plan['video_fps'],timeout_s=plan['request_timeout_ms']//1000))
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
            st.json(latest,expanded=False)
            if latest.get('status')=='completed':
                st.success('Response stored for review. No annotation was verified or human label overwritten.')
                if latest.get('clip_observations'):st.write(latest['clip_observations'])
    return state


def initial_panel(store,game,prefix):
    rows=proposals(store,game['id']);pending=[p for p in rows if p['status']=='pending']
    st.metric('Initial event proposals awaiting review',len(pending))
    if not pending:return
    with st.expander('Pending initial possessions and shots',expanded=True):
        st.caption('These are AI proposals, not confirmed events. Review the motion and team evidence. Create the parent possession draft before its shot drafts. Draft creation accepts event existence/bounds only; tactic/mechanics labels remain separate pending suggestions.')
        seq=st.selectbox('Initial proposal',[p['seq'] for p in pending],format_func=lambda q:next(f"{p['kind']} {p['id']}" for p in pending if p['seq']==q),key=prefix+'initial_selected')
        p=next(p for p in pending if p['seq']==seq)
        st.write('Stable proposed ID:',p['id']);st.write('Event bounds / link:',p['record'])
        st.write('Event evidence:',p['evidence']);st.write('Proposed fields:',p['fields'])
        for flag in p['flags']:st.warning(flag)
        st.caption(f"Backend: {p['backend_version']} · {p['analysis_timestamp']} · needs human review")
        if st.checkbox('Play proposal with 3 seconds of context',key=prefix+'initial_play'):
            a=max(0,p['evidence']['start_s']-3);b=min(game['duration_s'],p['evidence']['end_s']+3)
            try:
                clip=review_clip(game['video_path'],a,b)
                components.html(review_player_html(clip,a,b,game.get('video_metadata',{}).get('fps',25)),height=570)
            except (ValueError,OSError) as exc:st.error(str(exc))
        with st.form(prefix+str(seq)+'initial_decision'):
            reviewer=st.text_input('Event reviewer')
            note=st.text_area('Human evidence for event existence, team and boundaries')
            watched=st.checkbox('I reviewed the original video and these event boundaries')
            decision=st.selectbox('Initial event decision',['Create draft for field review','Reject event proposal'])
            submitted=st.form_submit_button('Save initial event decision')
        if submitted:
            try:
                if not watched:raise ValueError('Review the original motion before creating or rejecting an event')
                decide(store,game['id'],seq,'create_draft' if decision.startswith('Create') else 'reject',reviewer,note);st.rerun()
            except ValueError as exc:st.error(str(exc))
