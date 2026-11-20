"""Explicit labels and validation shared by the UI, imports and tests."""
import math

STATUSES = ("draft", "verified", "excluded")
from .categories import DEFINITIONS
ACTIONS = tuple(DEFINITIONS["primary_action"])
DRIBBLE_MOVES = tuple(DEFINITIONS["dribble_move"])


def primary_action(row):
    return row.get("primary_action") or row.get("action") or "unknown"


def canonical_possession(row):
    value=primary_action(row)
    normalized=dict(row)
    if 'action' in row and row['action']!=value:
        normalized.setdefault('legacy_action',row['action'])
    normalized.update(primary_action=value,action=value)
    return normalized


ZONES = ("unknown", "near_basket", "inside_arc", "outside_arc")
SHOT_TYPES = tuple(DEFINITIONS["shot_type"])
PRESSURES = ("unknown", "open", "contested", "heavily_contested")
RESULTS = ("unknown", "made", "missed")
ENDINGS = ("unknown", "made_basket", "defensive_rebound", "turnover", "period_end", "other")


def text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} is required")


def number(value, label, low=0, high=float("inf")):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{label} must be a finite number")
    if not low <= value <= high:
        raise ValueError(f"{label} must be between {low} and {high}")


def choice(value, values, label):
    if value not in values:
        raise ValueError(f"{label} must be one of {values}")


def validate_game(game):
    for k in ("id", "title", "team", "opponent"):
        text(game.get(k), k)
    if game["team"] == game["opponent"]:
        raise ValueError("Team and opponent must differ")
    number(game.get("duration_s"), "duration_s", 0.01)
    if not isinstance(game.get("roster"), list) or (not game["roster"] and not game.get("roster_pending")):
        raise ValueError("Provide the selected team's roster as a list of player labels")
    for player in game["roster"]:
        text(player, "player")
    if len(set(game["roster"])) != len(game["roster"]):
        raise ValueError("Roster contains duplicates")


def validate_record(kind, row, game):
    if row.get("team",game["team"])!=game["team"]:raise ValueError("Record team must match selected match team")
    text(row.get("id"), "id")
    choice(row.get("status"), STATUSES, "status")
    text(row.get("annotator"), "annotator")
    for field in ('score_before','score_after'):
        if row.get(field) is not None:
            number(row[field],field)
            if int(row[field])!=row[field]:raise ValueError('Score readings must be whole numbers')
    if 'replay_of' in row and not isinstance(row['replay_of'],str):raise ValueError('replay_of must be an ID string')
    if 'live_status' in row:choice(row['live_status'], ('unknown','live','replay','interrupted'), 'live_status')
    if 'dribble_move' in row:
        choice(row['dribble_move'], DRIBBLE_MOVES, 'dribble_move')
    if 'action_sequence' in row and not isinstance(row['action_sequence'], str):
        raise ValueError('action_sequence must be chronological descriptive text')
    if kind == "possession":
        number(row.get("start_s"), "start_s", 0, game["duration_s"])
        number(row.get("end_s"), "end_s", 0, game["duration_s"])
        if row["end_s"] <= row["start_s"]:
            raise ValueError("Possession end must follow start")
        previous=row['start_s']
        moves=row.get('dribble_sequence',[])
        if not isinstance(moves,list):raise ValueError('Expected chronological dribble sequence')
        if len(moves)>1 and any(isinstance(m,dict) and m.get('move')=='none_observed' for m in moves):
            raise ValueError('none_observed cannot accompany a visible move')
        for move in moves:
            if not isinstance(move,dict):raise ValueError('Expected a structured dribble sequence')
            choice(move.get('move'),DRIBBLE_MOVES,'move')
            if move.get('video_s') is not None:
                number(move['video_s'],'move timestamp',previous,row['end_s'])
                previous=move['video_s']
        choice(primary_action(row), ACTIONS, "primary_action")
        choice(row.get("ending"), ENDINGS, "ending")
        if row.get("complete") is not None and type(row.get("complete")) is not bool:
            raise ValueError("complete must be true/false")
        if row.get("points") is not None:
            number(row["points"], "points")
            if int(row["points"]) != row["points"]:
                raise ValueError("Points must be whole numbers")
        if row["status"] == "verified" and row.get("complete") is True:
            if row.get("points") is None or row["ending"] == "unknown":
                raise ValueError("A complete verified possession needs points and ending")
    elif kind == "shot":
        choice(row.get("attempt_kind","field_goal"),("field_goal","free_throw","unknown"),"attempt kind")
        if row.get("attempt_kind")=="free_throw" and row.get("value")!=1:raise ValueError("Free throw potential value must be 1")
        text(row.get("possession_id"), "possession_id")
        number(row.get("video_s"), "video_s", 0, game["duration_s"])
        for field in ('release_interval','outcome_interval'):
            interval=row.get(field)
            if interval is not None:
                if not isinstance(interval,list) or len(interval)!=2:raise ValueError('Expected original-video interval')
                number(interval[0],field,0,game['duration_s'])
                number(interval[1],field,interval[0],game['duration_s'])
        if row.get('waved_off') is not None and type(row['waved_off']) is not bool:raise ValueError('Expected boolean waved_off')
        jersey=row.get('jersey_number','')
        if jersey and (not isinstance(jersey,str) or not jersey.isascii() or not jersey.isdigit() or len(jersey)>2):
            raise ValueError('Jersey number must be one or two digits')
        choice(row.get("player"), [*game["roster"], "unknown", *(['#'+jersey] if jersey else [])], "player")
        for field, options in (("zone", ZONES), ("shot_type", SHOT_TYPES),
                               ("pressure", PRESSURES), ("result", RESULTS)):
            choice(row.get(field), options, field)
        if (row.get("value") not in (1, 2) or isinstance(row.get("value"), bool)) and not (row.get("value") is None and row["status"] in ("draft","excluded")):
            raise ValueError("Field-goal value must be 1 or 2; free throws are separate")
        if row.get("value") is not None and row["zone"] == "outside_arc" and row["value"] != 2:
            raise ValueError("Outside-arc field goals must have value 2")
        if row.get("value") is not None and row["zone"] in ("near_basket", "inside_arc") and row["value"] != 1:
            raise ValueError("Inside-arc field goals must have value 1")
        if row.get('game_clock'):
            from .review import valid_clock
            if not valid_clock(row['game_clock']):raise ValueError('Invalid game clock')
        if row.get("shot_clock_s") is not None:
            number(row["shot_clock_s"], "shot_clock_s", 0, 12)
    else:
        raise ValueError("Unknown record kind")
