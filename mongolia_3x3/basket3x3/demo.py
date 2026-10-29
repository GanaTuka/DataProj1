"""Invented fixtures only. No actual athlete statistics."""
def seed(store):
    game_id = "DEMO_SYNTHETIC"
    if any(g["id"] == game_id for g in store.games()):
        return game_id
    store.add_game(dict(id=game_id, title="SYNTHETIC DEMO — not a real match",
                        team="Example selected team", opponent="Example opponent", duration_s=600,
                        roster=["Example A", "Example B"], video_path="", source_url="", synthetic=True))
    for i, (value, result, action) in enumerate([
        (2,"made","handoff"), (2,"missed","handoff"), (1,"made","cut"),
        (1,"missed","isolation"), (2,"unknown","on_ball_screen")], 1):
        pid = f"p{i:03}"
        store.save(game_id, "possession", dict(id=pid, start_s=i*20., end_s=i*20.+10,
                   action=action, ending="unknown" if result == "unknown" else "made_basket" if result == "made" else "defensive_rebound",
                   complete=result != "unknown", points=None if result == "unknown" else value if result == "made" else 0,
                   status="verified", annotator="synthetic generator", notes="Invented example"))
        store.save(game_id, "shot", dict(id=f"s{i:03}", possession_id=pid, video_s=i*20.+7,
                   player="Example A" if i%2 else "Example B", value=value,
                   zone="outside_arc" if value==2 else "near_basket", shot_type="catch_and_shoot" if value==2 else "layup",
                   pressure="open", result=result, shot_clock_s=None, game_clock="",
                   status="verified", annotator="synthetic generator", notes="Invented example"))
    return game_id
