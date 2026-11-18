"""Run with: streamlit run app.py"""
import json
import os
from pathlib import Path
import pandas as pd
import streamlit as st
from basket3x3.config import load_local_environment
from basket3x3.store import Store
from basket3x3.pilot_ui import pilot_panel, initial_panel
from basket3x3.review import validate_bundle, csv_text
from basket3x3.schema import DRIBBLE_MOVES, primary_action, STATUSES, ACTIONS, ENDINGS, ZONES, SHOT_TYPES, PRESSURES, RESULTS
from basket3x3.analytics import shot_summary, tactic_summary, quality
from basket3x3.video import inspect_video, frame_at, review_clip

load_local_environment()

st.set_page_config(page_title="Mongolia 3x3 · Video Lab", layout="wide")


def pick(label, options, value, key):
    return st.selectbox(label, options, index=list(options).index(value), key=key)


def save_record(store, gid, kind, row, rev):
    try:
        store.save(gid, kind, dict(next((r for r in store.records(gid,kind) if r["id"]==row["id"]), {}), **row), rev)
    except ValueError as exc:
        st.error(str(exc))
    else:
        st.session_state["notice"] = f"Saved {kind} {row['id']}"
        st.rerun()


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


def record_context(store,game,row,kind,prefix):
    if not row:return
    if row.get('ai_generated'):st.caption('AI draft · editable, not verified')
    if row.get('ai_comment'):st.write('Gemini comment:',row['ai_comment'])
    bounds=row.get('ai_boundaries',{})
    if bounds and not all(bounds.get(k,False) for k in ('start_known','end_known')):
        st.warning('Incomplete boundary: inspect the clip and correct start/end times in the editor.')
    a=row.get('start_s',row.get('video_s',0));b=row.get('end_s',a)
    st.caption(f'Original video: {a:g}–{b:g} seconds')
    if st.button('Play event clip',key=prefix+'clip'):
        try:st.video(str(review_clip(game['video_path'],max(0,a-3),min(game['duration_s'],b+3))))
        except (ValueError,OSError) as exc:st.error(str(exc))
    if row['status']=='draft' and st.button('Delete draft',key=prefix+'delete'):
        try:
            store.delete_draft(game['id'],kind,row['id'],row['revision'])
            st.rerun()
        except ValueError as exc:st.error(str(exc))


def possession_editor(store, game, rows):
    st.subheader("1 · Label a possession")
    st.caption("One selected-team control sequence. Keep offensive rebounds and retained possession together. See docs/ANNOTATION_GUIDE.md.")
    if st.session_state.get("p_select") not in ["+ New"]+[r["id"] for r in rows]:st.session_state["p_select"]="+ New"
    selected = st.selectbox("Possession to edit", ["+ New"] + [r["id"] for r in rows], key="p_select")
    old = next((r for r in rows if r["id"] == selected), {})
    prefix = f"p_{game['id']}_{selected}_"
    record_context(store,game,old,"possession" if prefix.startswith("p_") else "shot",prefix)
    with st.form(prefix+"form"):
        rid = st.text_input("Possession ID", old.get("id", ""), disabled=bool(old), key=prefix+"id")
        left, right = st.columns(2)
        start = left.number_input("Start: video seconds", min_value=0., value=float(old.get("start_s", 0)), key=prefix+"start")
        end = right.number_input("End: video seconds", min_value=0., value=float(old.get("end_s", 10)), key=prefix+"end")
        action = pick("Primary action", ACTIONS, primary_action(old), prefix+"action")
        sequence = st.text_area("Action sequence (chronological)", old.get('action_sequence',''), key=prefix+'sequence')
        move = pick('Dribble move', DRIBBLE_MOVES, old.get('dribble_move','unknown'), prefix+'move')
        ending = pick("Possession ending", ENDINGS, old.get("ending", "unknown"), prefix+"ending")
        complete_label = pick("Possession completeness (including resulting free throws)", ['unknown','incomplete','complete'],
                              {None:'unknown',False:'incomplete',True:'complete'}[old.get('complete')], prefix+'complete')
        complete = {'unknown':None,'incomplete':False,'complete':True}[complete_label]
        points_known = st.checkbox("Total points known", old.get("points") is not None, key=prefix+"known")
        points = st.number_input("Points including linked free throws", min_value=0, value=None if old.get("points") is None else int(old["points"]), key=prefix+"points")
        status = pick("Review status", STATUSES, old.get("status", "draft"), prefix+"status")
        annotator = st.text_input("Annotator", old.get("annotator", "Human"), key=prefix+"who")
        notes = st.text_area("Notes / action sequence / uncertainty", old.get("notes", ""), key=prefix+"notes")
        submitted = st.form_submit_button("Save possession")
    if submitted:
        save_record(store, game["id"], "possession", dict(id=rid.strip(), start_s=start, end_s=end, action=old.get("action",action), primary_action=action, action_sequence=sequence, dribble_move=move,
                    ending=ending, complete=complete, points=points if points_known and points is not None else None,
                    status=status, annotator=annotator.strip(), notes=notes), old.get("revision", 0))


def shot_editor(store, game, shots, possessions):
    st.subheader("2 · Label a field-goal attempt")
    if not possessions:
        st.info("Save a possession first."); return
    st.caption("Do not log free throws here. Use possession points for their contribution. Unknown is not a miss.")
    if st.session_state.get("s_select") not in ["+ New"]+[r["id"] for r in shots]:st.session_state["s_select"]="+ New"
    selected = st.selectbox("Shot to edit", ["+ New"]+[s["id"] for s in shots], key="s_select")
    old = next((s for s in shots if s["id"] == selected), {})
    prefix = f"s_{game['id']}_{selected}_"
    record_context(store,game,old,"possession" if prefix.startswith("p_") else "shot",prefix)
    with st.form(prefix+"form"):
        rid = st.text_input("Shot ID", old.get("id", ""), disabled=bool(old), key=prefix+"id")
        ids = [p["id"] for p in possessions]
        pid = pick("Linked possession", ids, old.get("possession_id", ids[0]), prefix+"pid")
        timestamp = st.number_input("Release: video seconds", min_value=0., value=float(old.get("video_s", 0)), key=prefix+"time")
        player = pick("Shooter", ["unknown"]+game["roster"], old.get("player", "unknown"), prefix+"player")
        value = pick("Shot value", [None, 1, 2], old.get("value"), prefix+"value")
        zone = pick("Court zone", ZONES, old.get("zone", "unknown"), prefix+"zone")
        shot_type = pick("Shot type", SHOT_TYPES, old.get("shot_type", "unknown"), prefix+"type")
        move = pick('Dribble move', DRIBBLE_MOVES, old.get('dribble_move','unknown'), prefix+'move')
        pressure = pick("Pressure at release", PRESSURES, old.get("pressure", "unknown"), prefix+"pressure")
        result = pick("Outcome", RESULTS, old.get("result", "unknown"), prefix+"result")
        clock_known = st.checkbox("Shot clock readable", old.get("shot_clock_s") is not None, key=prefix+"clock_known")
        shot_clock = st.number_input("Shot-clock seconds at release", min_value=0., max_value=12., value=float(old.get("shot_clock_s") or 0), key=prefix+"clock")
        game_clock = st.text_input("Displayed game clock (optional)", old.get("game_clock", ""), key=prefix+"game_clock")
        status = pick("Review status", STATUSES, old.get("status", "draft"), prefix+"status")
        annotator = st.text_input("Annotator", old.get("annotator", "Human"), key=prefix+"who")
        notes = st.text_area("Notes", old.get("notes", ""), key=prefix+"notes")
        submitted = st.form_submit_button("Save shot")
    if submitted:
        save_record(store, game["id"], "shot", dict(id=rid.strip(), possession_id=pid, video_s=timestamp, player=player,
                    value=value, zone=zone, shot_type=shot_type, dribble_move=move, pressure=pressure, result=result,
                    shot_clock_s=shot_clock if clock_known else None, game_clock=game_clock,
                    status=status, annotator=annotator.strip(), notes=notes), old.get("revision", 0))


def main(store):
    st.title("Mongolia 3x3 · Video Lab")
    st.caption("Women's national team · Shooting outcomes and offensive tactics · Local research starter")
    if "notice" in st.session_state:
        st.success(st.session_state.pop("notice"))
    register(store)
    games = store.games()
    if not games:
        st.info("Register your first video above, or run: basket3x3 demo")
        return
    lookup = {g["id"]: g for g in games}
    gid = st.sidebar.selectbox("Match", list(lookup), format_func=lambda k: lookup[k]["title"], key="game_id")
    game = lookup[gid]
    if game.get("synthetic"):
        st.warning("SYNTHETIC DEMO: invented players and outcomes. No real Mongolia statistics.")
    shots, possessions = store.records(gid, "shot"), store.records(gid, "possession")
    review, analysis, export = st.tabs(["Review & annotate", "Analysis", "Export"])
    with review:
        pilot_panel(store,game,f'review_{gid}_')
        initial_panel(store,game,f'review_{gid}_')
        game=store.game(gid)
        shots,possessions=store.records(gid,'shot'),store.records(gid,'possession')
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
            st.info("No local video available for this match. Demo annotations still work.")
        possession_editor(store, game, possessions)
        shot_editor(store, game, shots, possessions)
        st.subheader("Current records")
        st.dataframe(pd.DataFrame(possessions), width="stretch")
        st.dataframe(pd.DataFrame(shots), width="stretch")
    with analysis:
        st.write("Coverage", quality(shots, possessions))
        group = st.selectbox("Group shots by", ["player", "zone", "shot_type", "dribble_move", "pressure", "value"])
        summary = pd.DataFrame(shot_summary(shots, possessions, group))
        if summary.empty:
            st.info("No verified shots to analyze yet.")
        else:
            st.dataframe(summary, width="stretch")
            st.bar_chart(summary.set_index("group")[["attempts", "made"]])
        st.caption("Attempts exclude unknown results and draft/excluded shots. Excluded possessions suppress linked shots. Wilson intervals are descriptive binomial intervals; shots within games may be dependent.")
        tactics = pd.DataFrame(tactic_summary(possessions))
        st.subheader("Possession outcomes by primary action")
        if tactics.empty:
            st.info("Verify complete possessions with known points to calculate tactical statistics.")
        else:
            st.dataframe(tactics, width="stretch")
            st.bar_chart(tactics.set_index("action")[["points_per_possession"]])
        st.caption("Only complete verified possessions. Points include entered free throws. These are associations, not causal rankings or automatic coaching prescriptions.")
    with export:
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
        for label,rows,kind in (("shots",shots,'shot'),("possessions",possessions,'possession')):
            st.download_button(f"Download {label} CSV",csv_text(rows,kind),file_name=f"{label}.csv",mime="text/csv",disabled=bool(errors))
        st.download_button('Download field reviews and suggestions',json.dumps({k:v for k,v in bundle.items() if k not in ('game','shots','possessions')},indent=2,ensure_ascii=False),file_name='review_metadata.json',mime='application/json')
        st.info('Downloads preserve IDs and blank points. Suggestions and evidence are separate from CSV labels and are included in JSON. Original files are never overwritten by downloads.')



store = Store(os.environ.get("BASKET3X3_DB", "data/project.sqlite"))
try:
    main(store)
finally:
    store.close()
