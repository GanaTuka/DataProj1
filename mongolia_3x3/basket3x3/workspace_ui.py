"""Match overview and chronological event presentation."""
from pathlib import Path
import pandas as pd
import streamlit as st
from .analytics import shot_summary


def clock(seconds):
    minutes, remainder = divmod(float(seconds), 60)
    return f"{int(minutes)}:{remainder:05.2f}"


def event_time(row):
    if "video_s" in row:
        return clock(row["video_s"])
    return f"{clock(row['start_s'])}–{clock(row['end_s'])}"


def event_selector(kind, rows, key):
    ordered = sorted(rows, key=lambda row: row.get("video_s", row.get("start_s")))
    labels = {row["id"]: f"{event_time(row)} · {row.get('shot_type', row.get('primary_action', row.get('action', 'unknown'))).replace('_', ' ')} · {row['status']}" for row in ordered}
    if st.session_state.get(key) not in labels:
        st.session_state[key] = "+ New"
    return st.selectbox(f"{kind} to edit", ["+ New", *labels], format_func=lambda rid: labels.get(rid, f"+ Add {kind.lower()}"), key=key)


def event_timeline(game, kind, rows):
    st.markdown("#### Event timeline")
    gid = game["id"]
    status = st.selectbox("Filter timeline by status", ["All", "Draft", "Verified", "Excluded"],
                          key=f"status_{gid}_{kind}")
    ordered = sorted((r for r in rows if status == "All" or r["status"] == status.lower()),
                     key=lambda r: r.get("video_s", r.get("start_s")))
    if not ordered:
        st.info(f"No {kind.lower()} match this status.")
        return
    st.caption("Select a row to open its editor and video clip.")
    records = [{"Video time": event_time(r), "Status": r["status"].title(),
                "Action": r.get("shot_type", r.get("primary_action", r.get("action", "unknown"))).replace("_", " "),
                "Outcome": r.get("result", r.get("ending", "unknown")).replace("_", " "),
                "Annotator": r.get("annotator")} for r in ordered]
    key = f"timeline_{gid}_{kind}_{status}"
    def open_selected():
        indices = st.session_state[key]["selection"]["rows"]
        if indices:
            row = ordered[indices[0]]
            prefix = "p" if kind == "Possessions" else "s"
            st.session_state[prefix + "_select"] = row["id"]
            if Path(game.get("video_path") or "").is_file():
                st.session_state[f"{prefix}_{gid}_{row['id']}_clip"] = True

    st.dataframe(pd.DataFrame(records), key=key, on_select=open_selected, selection_mode="single-row",
                 hide_index=True, width="stretch", height=min(240, 40 + 36 * len(records)))


def overview(shots, possessions, team=None):
    st.subheader("Match overview")
    data = shot_summary(shots, possessions, team=team)
    attempts = sum(group["attempts"] for group in data)
    made = sum(group["made"] for group in data)
    cards = st.columns(3)
    cards[0].metric("Possessions logged", len(possessions))
    cards[1].metric("Shots logged", len(shots))
    cards[2].metric("Verified shooting", f"{100*made/attempts:.1f}%" if attempts else "—")
    st.caption(f"{made} made from {attempts} eligible verified attempts with known outcomes.")
    if not possessions and not shots:
        st.info("Open Analyze to inspect the video or Review to add its first possession.")
        return
    st.markdown("#### Review status")
    st.dataframe(pd.DataFrame([{"Event": label, **{status.title(): sum(r["status"] == status for r in rows) for status in ("draft","verified","excluded")}} for label,rows in (("Possessions",possessions),("Shots",shots))]), hide_index=True, width="stretch")
    st.caption("Open Review to check a draft against the video and update its status.")
