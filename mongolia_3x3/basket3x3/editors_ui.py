import streamlit as st
from .workspace_ui import event_selector
from .schema import DRIBBLE_MOVES, primary_action, STATUSES, ACTIONS, ENDINGS, ZONES, SHOT_TYPES, PRESSURES, RESULTS
from .video import review_clip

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


def record_context(store,game,row,kind,prefix):
    if not row:return
    st.caption(f"{row['status'].title()} · {row.get('annotator','Unknown source')}")
    if row.get('ai_comment'):st.write('Gemini comment:',row['ai_comment'])
    bounds=row.get('ai_boundaries',{})
    if bounds and not all(bounds.get(k,False) for k in ('start_known','end_known')):
        st.warning('Incomplete boundary: inspect the clip and correct start/end times in the editor.')
    a=row.get('start_s',row.get('video_s',0));b=row.get('end_s',a)
    st.caption(f'Original video: {a:g}–{b:g} seconds')
    if st.checkbox('Play event clip',key=prefix+'clip'):
        try:st.video(str(review_clip(game['video_path'],max(0,a-3),min(game['duration_s'],b+3))))
        except (ValueError,OSError) as exc:st.error(str(exc))
    if row['status']=='draft' and st.button('Delete draft',key=prefix+'delete'):
        try:
            store.delete_draft(game['id'],kind,row['id'],row['revision'])
            st.rerun()
        except ValueError as exc:st.error(str(exc))


def possession_editor(store, game, rows):
    st.subheader("Possession editor")
    st.caption("One selected-team control sequence. Keep offensive rebounds and retained possession together. See docs/ANNOTATION_GUIDE.md.")
    selected = event_selector("Possession", rows, "p_select")
    old = next((r for r in rows if r["id"] == selected), {})
    prefix = f"p_{game['id']}_{selected}_"
    record_context(store,game,old,"possession",prefix)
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
    st.subheader("Shot editor")
    if not possessions:
        st.info("Save a possession first."); return
    st.caption("Do not log free throws here. Use possession points for their contribution. Unknown is not a miss.")
    selected = event_selector("Shot", shots, "s_select")
    old = next((s for s in shots if s["id"] == selected), {})
    prefix = f"s_{game['id']}_{selected}_"
    record_context(store,game,old,"shot",prefix)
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


