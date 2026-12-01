"""Descriptive analysis of reviewed labels; never treats unknown as a miss."""
from collections import defaultdict
from math import sqrt


from .plays import eligible,awarded
from .schema import primary_action


def wilson(made, attempts):
    if not attempts:
        return None, None
    z = 1.96
    p = made / attempts
    denom = 1 + z*z / attempts
    center = (p + z*z / (2*attempts)) / denom
    radius = z * sqrt(p*(1-p)/attempts + z*z/(4*attempts*attempts)) / denom
    return max(0, center-radius), min(1, center+radius)


def shot_summary(shots, possessions, group_by="player", attempt_kind="field_goal", team=None):
    if group_by not in ("player", "zone", "shot_type", "dribble_move", "pressure", "value"):
        raise ValueError("Unsupported grouping")
    parents = {p["id"] for p in possessions if eligible(p) and (team is None or p.get("team") in (team,None,"","unknown"))}
    groups = defaultdict(list)
    for shot in shots:
        if eligible(shot) and shot.get("attempt_kind","field_goal")==attempt_kind and shot["status"] == "verified" and shot["possession_id"] in parents and shot.get("live_status") != "replay" and not shot.get("replay_of"):
            groups[str(shot.get(group_by,"unknown"))].append(shot)
    output = []
    for name, rows in sorted(groups.items()):
        known = [s for s in rows if s["result"] in ("made", "missed")]
        n = len(known)
        made = sum(s["result"] == "made" for s in known)
        values=[awarded(s) for s in known]
        points=sum(values) if None not in values else None
        lo, hi = wilson(made, n)
        output.append(dict(group=name, attempts=n, made=made, unknown_results=len(rows)-n,
                           fg_pct=100*made/n if n else None, fg_points=points,
                           fg_points_per_attempt=points/n if n and points is not None else None,
                           ci_low_pct=100*lo if lo is not None else None,
                           ci_high_pct=100*hi if hi is not None else None))
    if attempt_kind=="free_throw":
        for row in output:
            for key in ("fg_pct","fg_points","fg_points_per_attempt"):row[key.replace("fg_","ft_")]=row.pop(key)
    return output


def tactic_summary(possessions,shots=(),team=None):
    from .plays import scoring
    groups = defaultdict(list)
    for p in possessions:
        if not eligible(p) or (team and p.get("team") not in (team,None,"","unknown")): continue
        linked=[s for s in shots if s.get('possession_id')==p['id'] and eligible(s)]
        if p.get('points') is None and any(s.get('status')!='verified' for s in linked): continue
        p=dict(p,points=scoring(p,linked)["play_points"])
        if p["status"] == "verified" and p["complete"] is True and p["points"] is not None and p.get("live_status") != "replay" and not p.get("replay_of"):
            groups[primary_action(p)].append(p)
    return [dict(action=k, possessions=len(v), points=sum(p["points"] for p in v),
                 points_per_possession=sum(p["points"] for p in v)/len(v),
                 turnover_pct=100*sum(p["ending"] == "turnover" for p in v)/len(v))
            for k, v in sorted(groups.items())]


def quality(shots, possessions):
    excluded_parents = {p["id"] for p in possessions if p["status"] == "excluded"}
    return dict(shots_total=len(shots), shots_draft=sum(s["status"] == "draft" for s in shots),
                shots_excluded=sum(s["status"] == "excluded" or s["possession_id"] in excluded_parents for s in shots),
                possessions_total=len(possessions),
                possessions_used=sum(p["status"] == "verified" and p.get("complete") is True and p["points"] is not None for p in possessions))


def populations(shots, possessions, team):
    parents={p['id']:p for p in possessions}
    counts=defaultdict(int)
    for s in shots:
        p=parents.get(s['possession_id'])
        if p is None: reason='Missing possession link'
        elif not eligible(s) or not eligible(p): reason='Excluded, replay, duplicate or waved off'
        elif p.get('team') not in (team,None,'','unknown'): reason='Opponent possession'
        elif s.get('status')!='verified': reason='Provisional attempt'
        elif s.get('result') not in ('made','missed'): reason='Verified attempt with unresolved outcome'
        else: reason='Verified attempt with known outcome'
        counts[reason]+=1
    return dict(counts)
