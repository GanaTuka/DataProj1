"""Versioned operational labeling policy sent to every inference pass."""
POLICY_VERSION = '3x3-temporal-v1'
POLICY = '''Analyze the entire possession, not just a release frame. Return brief observable
video evidence, never hidden reasoning or self-reported accuracy probabilities.
ISOLATION: the handler individually attacks during the final shot/advantage-creating
phase, with no teammate screen directly creating that advantage. Ball ownership,
several seconds of dribbling or no screen in a single frame are insufficient.
ON_BALL_SCREEN: a teammate establishes a screening position in the on-ball defender's
path, and the handler uses it for an advantage. Contact is not required; a nearby
teammate or a defensive switch alone is insufficient.
PULL_UP: visible dribble -> gather -> upward shooting motion -> release. No complete
stop or same-spot landing is required.
CATCH_AND_SHOOT: visible catch -> shooting motion without an intervening dribble.
STEP_BACK: visible backward step/hop creating separation before the shot; exclude
camera movement, in-air fadeaway, and defender retreat.
PULL_BACK_DRIBBLE: retreat while keeping the dribble alive to create space/reset;
it need not result in a shot. A step-back may also be a pull-up. Use separate fields.
Primary action is the action directly creating the final shot or decisive advantage.
Screen -> immediate pull-up: on_ball_screen + pull_up.
Individual attack -> pull-up: isolation + pull_up only with the full required evidence.
Retreat dribble -> renewed individual drive: isolation + pull_back_dribble if visible.
Screen -> recovered defense -> clear reset -> independent attack: isolation only if
the reset and attack are visible; retain earlier screen in chronological action_sequence.
Screen -> switch -> immediate attack: preserve screen involvement; flag ambiguous
primary action and competing labels for human review. Never invent a rule from one case.
If required motion is obscured or between sampled frames, use unknown (null for numeric
fields, empty string for clocks), and state the missing evidence. Dense frames do not
prove correctness. Do not invent identities, clocks, points, outcomes or shot events.
Unknown is not false. No scoreboard change is not proof of a miss. Detect cuts,
interruptions and replays when evidence allows; otherwise live_status=unknown. Do not
count a replay again. Preserve IDs. Suggest corrections only for supplied records.
Check dribble/catch contradictions, links, outcome/points conflicts, possible missing
shots and replay duplicates. These flags are not proof of a replacement label.
Never automatically verify labels or overwrite human decisions. Model agreement is
not independent verification. For competing labels cite observable evidence for each,
or explicitly describe what evidence is missing. Keep indistinguishable labels unknown.
'''
