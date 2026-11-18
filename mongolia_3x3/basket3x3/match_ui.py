"""Manual batch controls; rendering and previews never call Gemini."""
import streamlit as st
from .backends.gemini import create_backend
from .video import review_clip
from .match_analysis import prepare_match,get_job,run_match,retry_preview,remaining_gaps


def progress_summary(job):
    tasks=job['clips']+job['extras']+[t for p in job['clips'] for t in p.get('retry_clips',[])]
    return dict(initial_clips_completed=sum(t['status']=='completed' for t in job['clips']),
        failed_initial_clips=sum(t['status']=='failed' for t in job['clips']),remaining_gaps=remaining_gaps(job),
        initial_clips_total=len(job['clips']),request_attempts=sum(t['attempts'] for t in tasks),
        boundary_request_attempts=job['extra_attempts'],
        possessions_saved=sum(t.get('drafts',{}).get('possessions_saved',0) for t in tasks),
        shots_saved=sum(t.get('drafts',{}).get('shots_saved',0) for t in tasks),
        incomplete_boundaries=len(job.get('unresolved_boundaries',[])),status=job['status'])


def match_panel(store,game,prefix,state,fps,timeout_s):
    with st.expander('Advanced · batch settings'):
        length=st.number_input('Clip length (seconds)',min_value=5.,max_value=60.,value=None if prefix+'batch_length' in st.session_state else 20.,step=5.,key=prefix+'batch_length')
        overlap=st.number_input('Clip overlap (seconds)',min_value=1.,max_value=59.,value=None if prefix+'batch_overlap' in st.session_state else 5.,step=1.,key=prefix+'batch_overlap')
        extras=st.number_input('Maximum extra boundary requests',min_value=0,max_value=5,value=None if prefix+'batch_extras' in st.session_state else 2,step=1,key=prefix+'batch_extras')
    try:
        plan=prepare_match(store,game['id'],state['model'],fps,timeout_s,length,overlap,extras,resume_job_id=st.session_state.get(prefix+'resume_job_id'))
    except (ValueError,OSError) as exc:
        st.info(str(exc));return
    job=get_job(store,plan['id'])
    total=len(plan['intervals']);test_count=min(3,total)
    completed=sum(t['status']=='completed' for t in job['clips']) if job else 0
    pending=sum(t['status'] not in ('completed','failed') for t in job['clips']) if job else total
    retry_count=sum(len(retry_preview(store,job,i)) for i,t in enumerate(job['clips']) if t['status']=='failed') if job else 0
    st.write(dict(model=plan['model'],source_video=plan['source'],duration_seconds=plan['duration_s'],
        clip_seconds=length,overlap_seconds=overlap,effective_video_fps=fps,request_timeout_ms=timeout_s*1000,
        initial_pass_requests=total,initial_requests_remaining=pending,
        extra_boundary_request_cap=extras,maximum_requests_without_manual_retries=total+extras,
        retry_requests_remaining=retry_count,remaining_request_upper_bound=pending+retry_count+max(0,extras-(job['extra_attempts'] if job else 0))))
    st.caption(f'Test first {test_count} clips: at most {test_count} initial requests, no extra boundary requests. Full analysis sends the source video sequentially in overlapping MP4 clips. Each request may incur charges; one SDK attempt per clip, automatic retries disabled.')
    st.caption('The selected model applies only to unfinished requests in this saved job. Completed clips keep their original models. Changing the timeout also preserves progress.')
    st.caption('Progress is saved after each clip. 504, ReadTimeout and 503 failures are saved as gaps while later clips continue. Resume analysis processes unattempted clips; use Retry failed clips for failed intervals. A timed-out request may already have been billed. Keep this dashboard session open while it runs.')
    if job:
        st.write('Saved progress',progress_summary(job))
        if job.get('error'):st.error(job['error'])
        with st.expander('Clip progress, saved drafts and skipped events'):
            st.json(dict(clips=job['clips'],boundary_checks=job['extras'],unresolved_boundaries=job.get('unresolved_boundaries',[]),boundary_skipped=job.get('boundary_skipped',[])),expanded=False)
    disabled=not state['ready'] or length>state['settings'].get('GEMINI_MAX_VIDEO_SECONDS',60) or bool(job and job['status']=='running')
    if job:
        failed=[i for i,t in enumerate(job['clips']) if t['status']=='failed']
        if failed:
            with st.expander('Retry failed clips',expanded=True):
                index=st.selectbox('Failed interval',failed,format_func=lambda i:f"{job['clips'][i]['interval'][0]:g}–{job['clips'][i]['interval'][1]:g} s",key=prefix+'retry_index')
                parent=job['clips'][index]
                bounds=retry_preview(store,job,index)
                st.write(dict(request_count=len(bounds),original_video_intervals_s=bounds,model=plan['model'],effective_video_fps=fps,request_timeout_ms=timeout_s*1000,retries=0))
                st.caption('Only these requests will be sent. Completed shorter clips are skipped. Shorter clips are offered only for a recorded timeout, including an earlier timeout before a later 503. A 503-only interval stays unsplit. No splitting or retries happen automatically. Failed requests may have been billed.')
                if st.button('Run retry' if not parent.get('retry_clips') else 'Resume retry',key=prefix+'run_retry',disabled=disabled):
                    try:
                        with st.spinner('Processing the previewed retry intervals…'):
                            run_match(store,plan,create_backend(video_fps=fps,timeout_s=timeout_s,model=plan['model']),retry_index=index)
                        st.rerun()
                    except (ValueError,OSError) as exc:st.error(str(exc))
    if job:
        candidates=[i for i,t in enumerate(job['clips']) if t['status'] in ('pending','failed') and not t.get('retry_clips')]
        if candidates:
            with st.expander('Test one unfinished clip',expanded=True):
                preferred=next((i for i in candidates if job['clips'][i]['interval']==job.get('preferred_test_interval')),candidates[0])
                chosen=st.selectbox('Unfinished test clip',candidates,index=candidates.index(preferred),format_func=lambda i:f"{job['clips'][i]['interval'][0]:g}–{job['clips'][i]['interval'][1]:g} s",key=prefix+'one_clip_index')
                a,b=job['clips'][chosen]['interval']
                st.write(dict(request_count=1,original_video_intervals_s=[[a,b]],model=plan['model'],effective_video_fps=fps,request_timeout_ms=timeout_s*1000))
                st.caption('Preview locally to choose clear live play. After the test, inspect the saved timestamps and clips in the editors before resuming the match. No boundary requests run during this test. Selecting a failed interval explicitly retries that original clip once with the chosen model.')
                if st.button('Preview test clip (local only)',key=prefix+'preview_one'):
                    try:st.video(str(review_clip(game['video_path'],a,b)))
                    except (ValueError,OSError) as exc:st.error(str(exc))
                if st.button('Test selected clip',key=prefix+'run_one',disabled=disabled):
                    try:
                        with st.spinner('Sending one test request…'):
                            run_match(store,plan,create_backend(video_fps=fps,timeout_s=timeout_s,model=plan['model']),test_index=chosen)
                        st.rerun()
                    except (ValueError,OSError) as exc:st.error(str(exc))
    left,right=st.columns(2)
    tested=bool(job and all(t['status'] in ('completed','failed') for t in job['clips'][:test_count]))
    test=left.button(f'Test first {test_count} clips',key=prefix+'test_match',disabled=disabled or tested)
    full=right.button('Resume analysis' if job and job['status']!='completed' else 'Analyze match',
                      key=prefix+'analyze_match',disabled=disabled or pending==0,type='primary')
    if test or full:
        display=st.empty()
        try:
            with st.spinner('Analyzing clips sequentially; saving each result…'):
                run_match(store,plan,create_backend(video_fps=fps,timeout_s=timeout_s,model=plan['model']),
                          first_clips=test_count if test else None,on_progress=lambda j:display.write(progress_summary(j)))
            st.rerun()
        except (ValueError,OSError) as exc:st.error(str(exc))
