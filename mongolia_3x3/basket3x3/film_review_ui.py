"""Display the offline visual review alongside the ordinary play editor."""
import json
from pathlib import Path

import streamlit as st

from .video import review_clip


def saved_review(store, game_id, plays, shots):
    row = store.db.execute(
        """SELECT payload FROM analysis_runs WHERE game_id=?
           AND json_extract(payload,'$.workflow')='full_video_frame_review'
           ORDER BY seq DESC LIMIT 1""", (game_id,)
    ).fetchone()
    if row is None:
        return None
    run = json.loads(row[0])
    children = store.db.execute(
        """SELECT payload FROM analysis_runs WHERE game_id=?
           AND json_extract(payload,'$.workflow') IN ('film_attempt_context','film_score_links')
           AND json_extract(payload,'$.parent_run_id')=? ORDER BY seq""",
        (game_id, run['run_id'])
    )
    audits = {data['workflow']: data for (payload,) in children if (data := json.loads(payload))}
    attempts = audits.get('film_attempt_context', {}).get('attempts', [])
    seen = {a['attempt_id'] for a in attempts}
    for shot in shots:
        if shot['id'] not in seen and shot.get('film_comment'):
            attempts.append(dict(attempt_id=shot['id'], possession_id=shot['possession_id'], video_s=shot['video_s'],
                                 finding='Close-up review', comment=shot['film_comment']))
    attempts.sort(key=lambda a: a['video_s'])
    shots_by_id = {s['id']: s for s in shots}
    for item in attempts:
        shot = shots_by_id.get(item['attempt_id'], {})
        if shot.get('film_comment'):
            item.update(comment=shot['film_comment'], finding='Close-up review')
        if shot.get('status') == 'excluded':
            item.update(comment=shot.get('exclusion_reason') or item['comment'], finding='Excluded')
    events = run['scoring_events']
    play_comments = {p['id']: p['film_comment'] for p in plays if p.get('film_comment')}
    links = {e['scoreboard_s']: e for e in audits.get('film_score_links', {}).get('links', [])}
    for event in events:
        event.update(links.get(event['scoreboard_s'], {}))
        shot = shots_by_id.get(event['attempt_id'], {})
        comment = shot.get('film_comment') or play_comments.get(event['possession_id'])
        if comment:
            event['comment'] = comment
    return run, events, attempts


def film_review_panel(store, game, plays, shots):
    review = saved_review(store, game['id'], plays, shots)
    if review is None:
        return {}, {}
    run, events, attempts = review
    labels = {p['id']: p['play_id'] for p in plays}
    with st.expander(f"Film review · {run['fps']} fps · {len(events)} scoring events"):
        st.write('Final score · ' + '  /  '.join(f'{k} {v}' for k, v in run['final_score'].items()))
        st.caption(f"{run['duration_s']:.2f} s of original footage · {run['frame_count']:,} frames sampled. {run['method']}")
        st.dataframe([{'Original seconds': f"{e['evidence_start_s']}–{e['evidence_end_s']}",
                       'Play': labels.get(e['possession_id'], 'Link open'), 'Points gained': e['points'],
                       'Team score': e['score_after'], 'Score visible at (s)': e['scoreboard_s'],
                       'Film observation': e['comment']} for e in events], hide_index=True)
        if st.toggle('Watch scoring evidence', key='film_watch_'+game['id']):
            event = st.selectbox('Scoring event', events, format_func=lambda e:
                f"{e['scoreboard_s']:.2f} s · {e['score_before']} → {e['score_after']} · {labels.get(e['possession_id'], 'Link open')}")
            st.write(event['comment'])
            try:
                if not Path(game['video_path']).is_file():
                    raise ValueError('The original video is unavailable at the registered path.')
                clip = review_clip(game['video_path'], event['evidence_start_s'], event['evidence_end_s'])
                st.video(str(clip))
            except (OSError, ValueError) as exc:
                st.error(str(exc))
        if attempts and st.toggle('Show attempt notes', key='film_notes_'+game['id']):
            st.dataframe([{'Play': labels.get(a['possession_id'], 'Link open'),
                           'Attempt time (s)': a['video_s'], 'Finding': a['finding'],
                           'Film observation': a['comment']} for a in attempts], hide_index=True)
        st.caption(f"{len(run['replay_intervals'])} replay or broadcast-review intervals are recorded in the match audit.")
    return ({e['possession_id']: e for e in events if e['possession_id']},
            {a['attempt_id']: a for a in attempts})
