import pandas as pd
from .plays import export_rows, eligible, commit_edits
from .categories import snapshot
import hashlib
import json
from pathlib import Path

import streamlit as st

from .tracking import track


def tracking_panel(game, store):
    games = store.games()
    st.subheader("Person tracking")
    sources = {Path(g["video_path"]).resolve() for g in games
               if not g.get("synthetic") and Path(g.get("video_path") or "").is_file()}
    st.caption(f"{len(sources)} original match videos registered locally · target 10. Add videos through Register a local match.")
    duration = float(game["duration_s"])
    if not Path(game.get("video_path") or "").is_file() or duration <= 0:
        st.info("Register an available source video to track people.")
        return
    folder = Path("outputs/tracking") / hashlib.sha256(game["id"].encode()).hexdigest()[:20]
    st.write("Choose one continuous camera angle. YOLO detects people, including officials and spectators. ByteTrack follows each person within that segment.")
    plays, _ = export_rows(store, game["id"])
    options = {p["id"]:p for p in plays if ready(p) and p.get("team") in (None, "", game["team"], "unknown")}
    if not options:
        st.info("Review a live wide-angle attack in Event review to enable tracking.")
        return
    pid = st.selectbox("Attacking possession", sorted(options,key=lambda k:options[k]["start_s"]),
        format_func=lambda k: "Custom segment" if k is None else f"{options[k]['play_id']} · {options[k]['start_s']:.2f}–{options[k]['end_s']:.2f} s")
    play = options.get(pid)
    suffix = game["id"] + str(pid)
    start, end = play["tracking_window"]
    seconds=end-start
    st.caption(f"Reviewed live footage · {start:.2f}–{end:.2f} s")
    if st.button("Run YOLO and ByteTrack", disabled=start+seconds>duration):
        try:
            with st.spinner("Tracking people in the selected footage…"):
                track(game["video_path"], folder, start, seconds)
            st.success("Tracking run saved.")
        except Exception as exc:
            st.error(f"Tracking failed · {exc}")
    runs = sorted(folder.glob("*/run.json"), key=lambda p:p.stat().st_mtime, reverse=True)
    if play:
        matching=[]
        for candidate in runs:
            info=json.loads(candidate.read_text())
            interval=info.get("source_interval")
            if interval is None:
                old_csv=candidate.parent/"tracks.csv"
                if not old_csv.exists():continue
                times=pd.read_csv(old_csv,usecols=["video_s"])["video_s"]
                interval=(times.min(),times.max())
            if interval[0] < end and interval[1] > start:
                matching.append(candidate)
        runs=matching
    if not runs:
        st.caption("Run tracking to see results for this selection.")
        return
    path = st.selectbox("Saved tracking run", runs, format_func=lambda p:p.parent.name)
    info = json.loads(path.read_text())
    st.write(f"{info['status'].capitalize()} · {info['processed_frames']} frames · {info['device']}")
    if interval_inside(info,start,end) and info["status"] == "complete" and (path.parent/"tracking.mp4").is_file():
        with st.expander("All person tracks · diagnostic video"):
            st.video(str(path.parent/"tracking.mp4"))
    elif interval_inside(info,start,end) and (path.parent/"preview.jpg").is_file():
        st.image(str(path.parent/"preview.jpg"), caption="First processed frame with person detections")
    csv = path.parent/"tracks.csv"
    if csv.exists():
        if play and info["status"]=="complete" and Path(info["video"]["path"]).resolve()==Path(game["video_path"]).resolve():
            tracks = pd.read_csv(csv)
            tracks = tracks[(tracks.video_s>=start) & (tracks.video_s<end)]
            if tracks.empty:
                st.info("This run has no detections during the selected possession.")
            else:
                review_attack(store,game,play,path.parent.name,tracks)
        st.download_button("Download timestamped tracks", csv.read_bytes(), file_name=path.parent.name+"_tracks.csv")


def review_attack(store, game, play, run, tracks):
    st.subheader("Players in this attack")
    st.caption("Use the numbered video to identify attacking players. Enter a jersey only when visible. Coordinates are in original image pixels.")
    links = play.get("attack_tracks", {})
    drafts = play.get("attack_track_drafts", {})
    saved = links.get(run, drafts.get(run, {}))
    if run in drafts and run not in links:
        st.caption("Film-reviewed player suggestions · pending confirmation")
    ids = sorted(int(i) for i in tracks.track_id.unique())
    key = game["id"]+play["id"]+run+str(play["revision"])
    colors=game.get('kit_colors',{})
    use_kits=st.toggle("Suggest on-court players by jersey",value=bool(colors.get('team')),key="kits"+key,
                       disabled=not any(colors.values()),help="Set this match’s kit colors in Matches.")
    defaults=[i for i in ids if str(i) in saved]
    if use_kits:
        from .jerseys import team_votes
        try:
            votes=st.cache_data(show_spinner="Checking jersey colors and court surface…")(team_votes)(
                game["video_path"],tracks,colors)
            for side,ids_found in votes.items():
                st.caption(f"{game[side]} · "+(", ".join(map(str,ids_found)) or "No clear kit matches"))
            if run not in links and run not in drafts:
                defaults=votes.get('team',[])
        except ValueError as exc:
            st.warning(str(exc))
    chosen = st.multiselect("Attacking team track IDs", ids,
        default=defaults, key="attacking_"+key+str(use_kits)+str(colors))
    assignments = {}
    for i in chosen:
        previous = saved.get(str(i), {})
        col1,col2 = st.columns(2)
        jersey = col1.text_input(f"Track {i} jersey",previous.get("jersey",""),key=f"jersey{i}"+key)
        roles = ["Unknown","Ball handler","Screener","Receiver","Off-ball player"]
        role = col2.selectbox(f"Track {i} role",roles,index=roles.index(previous.get("role","Unknown")),key=f"role{i}"+key)
        assignments[str(i)] = dict(jersey=jersey.strip(),role=role)
    if chosen:
        subset=tracks[tracks.track_id.isin(chosen)].copy()
        subset["foot_x"]=(subset.x1+subset.x2)/2
        from .connections import render
        folder=Path("outputs/tracking") / hashlib.sha256(game["id"].encode()).hexdigest()[:20] / run
        try:
            st.video(str(render(game["video_path"],tracks,assignments,folder)))
            st.caption("Lines connect visible teammates at their feet and show spacing during the attack.")
        except (ValueError,OSError) as exc:st.error(str(exc))
        st.dataframe(subset[["video_s","track_id","foot_x","y2"]].rename(columns={"y2":"foot_y"}),hide_index=True)
    labels = list(dict.fromkeys([*snapshot(store)["definitions"]["primary_action"],play["primary_action"]]))
    roles_present = {v["role"] for v in assignments.values()}
    if {"Ball handler","Screener"} <= roles_present and "on_ball_screen" in labels:
        used = st.checkbox("The handler used this teammate’s screen to create the final advantage",
                           key="used_screen"+key)
        if used:
            st.caption("Suggested tactic · On-ball screen")
            if st.button("Use suggested tactic",key="apply_screen"+key):
                st.session_state["tactic"+key]="on_ball_screen"
    tactic=st.selectbox("Possession tactic",labels,index=labels.index(play["primary_action"]),key="tactic"+key)
    st.caption(play.get("film_comment") or play.get("ai_comment") or "Check the sequence that created the final advantage.")
    if st.button("Save players and tactic",key="save"+key):
        jerseys=[v["jersey"] for v in assignments.values() if v["jersey"]]
        if any(not v.isascii() or not v.isdigit() or len(v)>2 for v in jerseys):
            st.error("Use one or two digits for a jersey, or leave it blank.")
            return
        changes={}
        if assignments!=links.get(run):changes["attack_tracks"]={**links,run:assignments}
        if tactic!=play["primary_action"]:changes.update(primary_action=tactic,action=tactic)
        if changes:
            try:
                commit_edits(store,game["id"],[("possession",play,changes)])
            except ValueError as exc:
                st.error(str(exc))
                return
            st.session_state["notice"]="Attacking possession saved"
            st.rerun()

def interval_inside(info,start,end):
    interval=info.get("source_interval")
    return interval and start<=interval[0]<interval[1]<=end


def ready(play):
    window=play.get("tracking_window")
    return eligible(play) and window and play["start_s"]<=window[0]<window[1]<=play["end_s"]


def event_handoff(store,game):
    plays,_=export_rows(store,game["id"])
    active=[p for p in plays if eligible(p)]
    st.subheader("Review footage for tracking")
    st.caption(f"{sum(bool(ready(p)) for p in active)} of {len(active)} eligible plays have a reviewed live camera interval.")
    if not active:return
    p=st.selectbox("Review possession for tracking",sorted(active,key=lambda p:p["start_s"]),format_func=lambda p:f"{p['play_id']} · {p['start_s']:.2f}–{p['end_s']:.2f} s")
    key=game["id"]+p["id"]+str(p["revision"])
    bounds=p.get("tracking_window") or [p["start_s"],p["end_s"]]
    a=st.number_input("Live wide-angle start",value=float(bounds[0]),key="a"+key)
    b=st.number_input("Live wide-angle end",value=float(bounds[1]),key="b"+key)
    valid=p["start_s"]<=a<b<=p["end_s"]
    if valid and st.checkbox("Watch selected footage",key="watch"+key):
        from .video import review_clip
        try:st.video(str(review_clip(game["video_path"],a,b)))
        except (ValueError,OSError) as exc:st.error(str(exc))
    if st.button("Confirm team attack and live wide angle",disabled=not valid,key="confirm"+key):
        commit_edits(store,game["id"],[("possession",p,{"tracking_window":[a,b]})])
        st.rerun()
    if st.button("Remove from tracking",disabled=not ready(p),key="remove"+key):
        commit_edits(store,game["id"],[("possession",p,{"tracking_window":None})])
        st.rerun()

    reason=st.selectbox("Whole-play exclusion",["Replay","Timeout or close-up","Opponent possession"],key="skip_reason"+key)
    if st.button("Exclude this entire play",key="skip"+key):
        changes={"tracking_window":None,"status":"excluded","exclusion_reason":reason}
        if reason=="Replay":changes["live_status"]="replay"
        commit_edits(store,game["id"],[("possession",p,changes)])
        st.rerun()
