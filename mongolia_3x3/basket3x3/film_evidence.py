"""Read match-scoped offline observations and their event links."""
import json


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


