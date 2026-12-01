"""Run with: streamlit run app.py"""
import json
import os
from pathlib import Path
import pandas as pd
import streamlit as st
from basket3x3.results_ui import results_panel, category_settings
from basket3x3.workspace_ui import overview, event_timeline
from basket3x3.editors_ui import possession_editor, shot_editor
from basket3x3.config import load_local_environment
from basket3x3.store import Store
from basket3x3.pilot_ui import pilot_panel, initial_panel
from basket3x3.review import validate_bundle, csv_text
from basket3x3.schema import DRIBBLE_MOVES, primary_action, STATUSES, ACTIONS, ENDINGS, ZONES, SHOT_TYPES, PRESSURES, RESULTS
from basket3x3.analytics import shot_summary, tactic_summary, quality
from basket3x3.video import inspect_video, frame_at, review_clip

load_local_environment()

st.set_page_config(page_title="Mongolia 3x3 · Video Lab", layout="wide")


def register(store):
    with st.expander("Register a local match", expanded=not store.games()):
        st.caption("Selected team's offensive possessions only. Enter actual roster labels; no athlete names are guessed.")
        with st.form("new_game"):
            gid = st.text_input("Unique game ID", placeholder="MGL_W_2025_JPN_01")
            title = st.text_input("Match title")
            team = st.text_input("Selected team", "Mongolia Women")
            opponent = st.text_input("Opponent")
            roster = st.text_area("Roster: one player label per line", placeholder="Jersey number — player name")
            roster_pending = st.checkbox("Roster not yet confirmed (keep identities unknown)")
            path = st.text_input("Local video path", placeholder="/home/you/Videos/match.mp4")
            source = st.text_input("Source URL (provenance only)")
            submitted = st.form_submit_button("Register match")
        if submitted:
            try:
                meta = inspect_video(path)
                store.add_game(dict(id=gid.strip(), title=title.strip(), team=team.strip(), opponent=opponent.strip(),
                                    roster=[v.strip() for v in roster.splitlines() if v.strip()], video_path=meta["path"],
                                    source_url=source.strip(), roster_pending=roster_pending, duration_s=meta["duration_s"], video_metadata=meta, synthetic=False))
                st.session_state["game_id"] = gid.strip()
                st.rerun()
            except (ValueError, OSError) as exc:
                st.error(str(exc))


def main(store):
    st.sidebar.title("3×3 Video Lab")
    if "notice" in st.session_state:
        st.success(st.session_state.pop("notice"))
    with st.sidebar:
        register(store)
    games = store.games()
    if not games:
        st.info("Register your first match video in the sidebar.")
        return
    lookup = {g["id"]: g for g in games}
    gid = st.sidebar.selectbox("Match", list(lookup), format_func=lambda k: lookup[k]["title"], key="game_id")
    game = lookup[gid]
    st.title(game["title"])
    st.caption(f"{game['team']} · {game['duration_s']/60:.1f} min of source video")
    shots, possessions = store.records(gid, "shot"), store.records(gid, "possession")
    plays, home, video, review, analysis, tracking, export, settings = st.tabs(["Plays","Overview", "Video analysis", "Event review", "Game statistics", "Tracking", "Reports & export","Settings"],key="pages_"+gid)
    with tracking:
        from basket3x3.tracking_ui import tracking_panel
        tracking_panel(game,store)
    with plays:
        from basket3x3.play_ui import plays_panel
        plays_panel(store,game)
    with settings:
        category_settings(store)
    with home:
        overview(shots, possessions)
    with video:
        pilot_panel(store,game,f'review_{gid}_')
    with review:
        from basket3x3.tracking_ui import event_handoff
        event_handoff(store,game)
        st.subheader("Review match events")
        st.caption("Choose an event by video time, play its clip and save corrections in the editor.")
        initial_panel(store,game,f'review_{gid}_')
        game=store.game(gid)
        shots,possessions=store.records(gid,'shot'),store.records(gid,'possession')
        with st.expander("Browse full match video"):
            path = Path(game.get("video_path") or "__no_video__")
            if path.is_file():
                t = st.number_input("Preview start: video seconds", min_value=0., max_value=float(game["duration_s"]), value=0., key=f"seek_{gid}")
                if st.checkbox("Show video player (can use substantial RAM for large files)", key=f"player_{gid}"):
                    st.video(str(path), start_time=t)
                if st.button("Show frame at preview time"):
                    try:
                        st.image(frame_at(path, t), caption=f"Approximate decoded frame at {t:.2f}s")
                    except ValueError as exc:
                        st.error(str(exc))
                st.caption("Player playback time is not captured automatically. Enter event timestamps manually. For large files, use VLC alongside this app.")
            else:
                st.info("No local video available for this match.")
        results_panel(store,game,possessions,shots)
        with st.expander('Detailed editor · add, edit or delete events'):
            kind = st.radio("Event type", ["Possessions", "Shots"], horizontal=True, key=f"review_kind_{gid}")
            rows = possessions if kind == "Possessions" else shots
            if rows:
                event_timeline(game, kind, rows)
            if kind == "Possessions":
                possession_editor(store, game, possessions)
            else:
                shot_editor(store, game, shots, possessions)
    with analysis:
        st.subheader("Verified shooting")
        st.caption("Compare makes and misses by shooter, court zone or shot mechanics.")
        group = st.selectbox("Group shots by", ["player", "zone", "shot_type", "dribble_move", "pressure", "value"])
        attempt_kind=st.radio("Attempt kind",["field_goal","free_throw"],horizontal=True)
        summary = pd.DataFrame(shot_summary(shots, possessions, group,attempt_kind))
        if summary.empty:
            st.info("No verified shots to analyze yet.")
        else:
            st.dataframe(summary, width="stretch")
            st.bar_chart(summary.assign(missed=summary["attempts"]-summary["made"]).set_index("group")[["made", "missed"]])
        st.caption("Attempts exclude unknown results and draft/excluded shots. Excluded possessions suppress linked shots. Wilson intervals are descriptive binomial intervals; shots within games may be dependent.")
        tactics = pd.DataFrame(tactic_summary(possessions,shots))
        st.subheader("Possession outcomes by primary action")
        if tactics.empty:
            st.info("Verify complete possessions with known points to calculate tactical statistics.")
        else:
            st.dataframe(tactics, width="stretch")
            st.bar_chart(tactics.set_index("action")[["points_per_possession"]])
        st.caption("Only complete verified possessions. Points include entered free throws. These are associations, not causal rankings or automatic coaching prescriptions.")
    with export:
        st.subheader("Download match reports")
        st.caption("Export event tables for analysis or the full match with annotation history.")
        with st.expander('Tracking dataset · original frames'):
            from basket3x3.frame_manifest import manifest,extract_sample
            from uuid import uuid4
            if Path(game.get('video_path') or '').is_file():
                if st.button('Prepare tracking manifest',key='manifest_'+gid):
                    with st.spinner('Fingerprinting original video…'):
                        st.session_state['frame_manifest_'+gid]=dict(manifest(store,gid),record_revisions=[(r['id'],r['revision']) for r in possessions+shots])
                data=st.session_state.get('frame_manifest_'+gid)
                revisions=[(r['id'],r['revision']) for r in possessions+shots]
                if data and data.get('record_revisions')!=revisions:data=None
                if data:
                    st.download_button('Download tracking manifest',json.dumps(data,indent=2),file_name='tracking_manifest.json')
                    candidates={s['attempt_id']:s for s in data['attempts'] if s['status']!='excluded'}
                    if candidates:
                        aid=st.selectbox('Frame sample attempt',list(candidates),format_func=lambda k:f"{candidates[k]['play_id']} · {candidates[k]['release_s']:g} s")
                        if st.button('Extract four original frames'):
                            dest=extract_sample(data,aid,Path('outputs/frame_samples')/uuid4().hex)
                            st.success(f'Saved original frames, PTS and separate box file in {dest}')
        issues=validate_bundle(game,possessions,shots)
        errors=[i for i in issues if i['level']=='error']
        if issues:st.dataframe(pd.DataFrame(issues),hide_index=True,width='stretch')
        if errors:st.error('Export blocked: resolve validation errors before exporting annotations.')
        else:st.success('IDs, timestamps, links and outcome consistency checked. Unknown labels remain unknown.')
        st.download_button('Download validation report',json.dumps(issues,indent=2),file_name='validation_report.json',mime='application/json')
        bundle=store.export(gid)
        bundle['field_reviews']=store.field_reviews(gid)
        bundle['suggestions']=store.suggestions(gid)
        st.download_button("Download match JSON",json.dumps(bundle,indent=2,ensure_ascii=False),file_name="match.json",mime="application/json",disabled=bool(errors))
        for label,rows,kind in (("shots",bundle["shots"],'shot'),("possessions",bundle["possessions"],'possession')):
            st.download_button(f"Download {label} CSV",csv_text(rows,kind),file_name=f"{label}.csv",mime="text/csv",disabled=bool(errors))
        st.download_button('Download field reviews and suggestions',json.dumps({k:v for k,v in bundle.items() if k not in ('game','shots','possessions')},indent=2,ensure_ascii=False),file_name='review_metadata.json',mime='application/json')
        st.info('Downloads preserve IDs and blank points. Suggestions and evidence are separate from CSV labels and are included in JSON. Original files are never overwritten by downloads.')



store = Store(os.environ.get("BASKET3X3_DB", "data/project.sqlite"))
try:
    main(store)
finally:
    store.close()
