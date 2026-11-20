"""Stable vocabulary IDs, editable definitions and per-request snapshots."""
import hashlib
import json

DEFINITIONS = {
    'primary_action': {
        'unknown': 'The decisive advantage or its lead-up is unclear.',
        'isolation': 'Individual attack against the on-ball defender. No teammate screen directly creates the decisive advantage. Dribbling alone is insufficient.',
        'on_ball_screen': 'A teammate screens the handler’s defender and the handler uses it. Contact is optional.',
        'off_ball_screen': 'A teammate screens for a player without the ball.',
        'handoff': 'Close transfer between teammates as part of the attack.',
        'cut': 'Purposeful off-ball movement into a receiving or scoring opportunity.',
        'post_up': 'Attack initiated from an established post position.',
        'other': 'Visible tactic outside the enabled categories.'},
    'shot_type': {
        'free_throw':'Uncontested foul-line attempt following an award.',
        'unknown': 'Shooting mechanics are unclear.', 'layup': 'Close finish on the move near the basket.',
        'catch_and_shoot': 'Catch followed by shooting motion without an intervening dribble.',
        'pull_up': 'Dribble, gather, upward shooting motion and release.', 'other': 'Visible shot outside the enabled categories.'},
    'dribble_move': {
        'not_applicable':'Dribbling mechanics do not apply to this event.',
        'unknown': 'Insufficient visibility to establish a move.',
        'pull_back_dribble': 'Backward retreat while keeping the dribble alive.',
        'step_back': 'Backward step or hop creates separation before shooting. A fadeaway during the jump alone is insufficient.',
        'crossover': 'Ball crosses in front from one hand to the other.',
        'between_the_legs': 'Ball passes between the legs during a dribble.',
        'behind_the_back': 'Ball transfers behind the back during a dribble.',
        'hesitation': 'Visible hesitation or pause in pace with a live dribble.',
        'spin': 'Handler rotates around the defender while maintaining control.',
        'other': 'Visible move outside enabled categories.',
        'none_observed': 'Movement sufficiently visible and no dribble move occurred.'}}


def snapshot(store):
    rows = store.db.execute("SELECT field,label,description,enabled FROM label_categories")
    overrides = {(field,label):(description,enabled) for field,label,description,enabled in rows}
    definitions = {}
    for field, labels in DEFINITIONS.items():
        definitions[field] = {}
        for label, default in labels.items():
            description, enabled = overrides.get((field,label), (default,True))
            if enabled:
                definitions[field][label] = description
    version = hashlib.sha256(json.dumps(definitions, sort_keys=True).encode()).hexdigest()[:16]
    return dict(version=version, definitions=definitions)


def save_categories(store, rows):
    with store.db:
        for row in rows:
            field,label = row['field'],row['label']
            if label not in DEFINITIONS.get(field,{}) or not row['description'].strip():
                raise ValueError('Every category needs an observable definition.')
            if label in ('unknown','other') and not row['enabled']:
                raise ValueError('Keep unknown and other enabled for uncertain and unlisted observations.')
            store.db.execute('INSERT OR REPLACE INTO label_categories VALUES (?,?,?,?)',
                             (field,label,row['description'].strip(),bool(row['enabled'])))
