"""Display the offline visual review alongside the ordinary play editor."""
from pathlib import Path

import streamlit as st

from .video import review_clip


from .film_evidence import saved_review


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
