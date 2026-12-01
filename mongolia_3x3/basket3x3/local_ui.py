"""Presentation of repeatable local evidence and imported observations."""
import subprocess
import streamlit as st

from .film_evidence import saved_review
from .scenes import camera_segments, scan_match, stored_windows, tracking_intervals


def local_panel(store, game):
    gid = game['id']
    st.subheader('Inspect the original footage')
    st.caption('Scan the full broadcast for camera transitions. Scores, shots and possessions have separate evidence.')
    if st.button('Run or resume local camera scan', key='scan_'+gid):
        bar = st.progress(0, text='Inspecting original video')
        try:
            scan_match(store, gid, progress=lambda i,n:bar.progress(i/n, text=f'Camera scan · {i}/{n} windows'))
        except (OSError,ValueError,subprocess.SubprocessError) as exc:
            st.error(str(exc))
    rows = stored_windows(store,gid)
    if not rows:
        st.info('No local camera windows processed for this match.')
        return
    jobs=list(dict.fromkeys(r['job'] for r in rows))
    job=st.selectbox('Camera scan',jobs,format_func=lambda j:j[:12]) if len(jobs)>1 else jobs[0]
    rows=[r for r in rows if r['job']==job]
    completed=sum(r['status']=='completed' for r in rows)
    st.write(f"Camera coverage · {completed}/{rows[0]['planned']} windows completed")
    for r in rows:
        if r['status']=='failed':
            st.error(f"{r['start_s']:g}–{r['end_s']:g} s · {r['evidence']['error']}")
    segments=camera_segments([(r['start_s'],r['end_s'],r['status'],r['evidence']) for r in rows])
    plays=store.records(gid,'possession')
    film=saved_review(store,gid,plays,store.records(gid,'shot'))
    replays=film[0].get('replay_intervals',[]) if film else []
    candidates=list(tracking_intervals(segments,plays,replays,game['team']))
    st.write(f'{len(segments)} candidate camera segments · {len(candidates)} tracking intervals supported by reviewed footage')
    with st.expander('Camera evidence and tracking intervals'):
        st.dataframe(candidates,hide_index=True)
        st.json(rows,expanded=False)
    with st.expander('Inspect camera footage for missing events'):
        if segments:
            interval=st.selectbox('Camera interval in original seconds',segments,
                                  format_func=lambda ab:f'{ab[0]:.2f}–{ab[1]:.2f} s',key='scene_'+gid)
            a,b=interval
            inside=[p for p in plays if p['start_s']<b and p['end_s']>a]
            st.caption(f'{len(inside)} overlapping possession records. Empty intervals are available for reference review.')
            if st.button('Inspect interval',key='inspect_scene_'+gid):
                from .video import review_clip
                from .scenes import court_proposals
                try:
                    st.video(str(review_clip(game['video_path'],a,b)))
                    st.json(court_proposals(game['video_path'],[interval]),expanded=False)
                except (ValueError,OSError) as exc:st.error(str(exc))
    if segments and st.button('Find wide court views',key='court_'+gid):
        from .scenes import scan_courts
        bar=st.progress(0)
        try:
            scan_courts(store,game,job,segments,rows[0]['config']['source_sha256'],
                        progress=lambda i,n:bar.progress(i/n,text=f'Checking court visibility · {i}/{n}'))
        except (ValueError,OSError) as exc:st.error(str(exc))
    import json
    current={tuple(interval) for interval in segments}
    wide=[json.loads(r[0]) for r in store.db.execute("""SELECT payload FROM analysis_runs WHERE game_id=?
        AND json_extract(payload,'$.scene_job')=? AND json_extract(payload,'$.scene')='court view candidate'""",(gid,job))]
    wide=[r for r in wide if (r['start_s'],r['end_s']) in current and
          not any(x<r['end_s'] and y>r['start_s'] for x,y in replays)]
    if wide:
        st.caption(f'{len(wide)} wide-view candidates after known replay exclusions. Team control and live status need separate evidence.')
        if st.checkbox('Track candidate camera segments instead of reviewed attacks',key='wide_batch_'+gid):
            candidates=[dict(start_s=r['start_s'],end_s=r['end_s'],possession_id=None) for r in wide]
    if candidates:
        device=st.selectbox('Tracking device',['auto','cpu'],key='batch_device_'+gid)
        if st.button(f'Track {len(candidates)} supported intervals',key='batch_'+gid):
            from .tracking_batch import run_batch
            bar=st.progress(0)
            try:
                report=run_batch(game,candidates,rows[0]['config']['source_sha256'],device=device,
                                 progress=lambda i,n:bar.progress(i/n,text=f'Tracking interval {i}/{n}'))
                st.dataframe(report,hide_index=True)
            except (ImportError,OSError,ValueError) as exc:st.error(str(exc))


def scoreboard_panel(store,game):
    import json
    import shutil
    from .scoreboard import POLAND_LAYOUT,scan_scoreboard
    gid=game['id']
    runs=[json.loads(row[0]) for row in store.db.execute("""SELECT payload FROM analysis_runs
        WHERE game_id=? AND json_extract(payload,'$.workflow')='scoreboard_ocr_v1' ORDER BY seq DESC""",(gid,))]
    with st.expander('Scoreboard readings'):
        if runs:
            result=st.selectbox('Saved scoreboard passage',runs,format_func=lambda r:str(r['config']['interval'])+' s')
            from .reconciliation import match_score_updates
            film=saved_review(store,gid,store.records(gid,'possession'),store.records(gid,'shot'))
            evidence=match_score_updates(result['team_changes'],film[1] if film else [])
            st.write('Score changes awaiting footage review',evidence)
            st.json(result,expanded=False)
        if not shutil.which('tesseract'):
            st.caption('New local readings require Tesseract OCR and English language data.')
            return
        start=st.number_input('Scoreboard passage start (s)',min_value=0.,key='ocr_start_'+gid)
        end=st.number_input('Scoreboard passage end (s)',min_value=0.,value=min(15.,float(game['duration_s'])),key='ocr_end_'+gid)
        layout=st.text_area('Overlay regions · normalized left, top, right, bottom',
                            json.dumps(POLAND_LAYOUT if gid=='MGL_VS_POL_WOMEN_2025_SEMIFINAL' else {}),key='regions_'+gid)
        if st.button('Read scoreboard passage',key='ocr_'+gid):
            try:
                with st.spinner('Reading original frames locally'):
                    scan_scoreboard(store,gid,start,end,json.loads(layout))
                st.rerun()
            except (ValueError,TypeError,OSError,subprocess.SubprocessError) as exc:st.error(str(exc))


def passage_panel(store,game):
    import json
    import pandas as pd
    from .passages import freeze,submit_reference
    from .video import review_clip
    gid=game['id']
    with st.expander('Independent passage annotation'):
        st.caption('Choose a continuous passage before viewing predictions. Include quiet footage and opponent attacks.')
        a=st.number_input('Reference start (s)',min_value=0.,key='ref_a_'+gid)
        b=st.number_input('Reference end (s)',min_value=0.,value=min(30.,float(game['duration_s'])),key='ref_b_'+gid)
        if st.button('Freeze passage and current predictions',key='freeze_'+gid):
            try:freeze(store,gid,a,b)
            except ValueError as exc:st.error(str(exc))
        items=[json.loads(r[0]) for r in store.db.execute("""SELECT payload FROM analysis_runs WHERE game_id=?
            AND json_extract(payload,'$.workflow')='reference_passage_v1' ORDER BY seq DESC""",(gid,))]
        if not items:return
        p=st.selectbox('Frozen passage',items,format_func=lambda p:str(p['interval'])+' s',key='ref_'+gid)
        key=p['run_id']
        if st.toggle('Watch blind reference footage',key='ref_watch_'+key):
            try:st.video(str(review_clip(game['video_path'],*p['interval'])))
            except (ValueError,OSError) as exc:st.error(str(exc))
        reviewer=st.text_input('Independent annotator ID',key='ref_who_'+key)
        ref=st.data_editor(pd.DataFrame({'video_s':pd.Series(dtype='float64'),'team':pd.Series(dtype=str),'result':pd.Series(dtype=str)}),
            num_rows='dynamic',key='ref_rows_'+key,column_config={
              'video_s':st.column_config.NumberColumn('Release in original seconds',required=True),
              'team':st.column_config.SelectboxColumn(options=[game['team'],game['opponent'],'unknown'],required=True),
              'result':st.column_config.SelectboxColumn(options=['made','missed','blocked','unknown'],required=True)})
        if st.button('Submit reference attempts' if len(ref) else 'Record reviewed passage with zero attempts',key='ref_save_'+key):
            try:
                saved=submit_reference(store,gid,key,reviewer,ref.to_dict('records'))
                st.success('Reference saved' if saved else 'Identical submission already saved')
            except ValueError as exc:st.error(str(exc))


def offline_panel(store,game):
    import json
    from .offline_events import import_observations
    gid=game['id']
    with st.expander('Import offline control and attempt observations'):
        st.caption('Import timestamped evidence for this original video. Reconstructed possessions remain candidates.')
        upload=st.file_uploader('Version 1 observation JSON',type='json',key='offline_'+gid)
        if upload and st.button('Import and reconstruct',key='import_'+gid):
            try:import_observations(store,gid,json.loads(upload.getvalue()))
            except (ValueError,OSError,TypeError) as exc:st.error(str(exc))
        saved=store.db.execute("""SELECT payload FROM analysis_runs WHERE game_id=? AND
            json_extract(payload,'$.workflow')='offline_transitions_v1' ORDER BY seq DESC LIMIT 1""",(gid,)).fetchone()
        if saved:st.json(json.loads(saved[0])['candidates'],expanded=False)
