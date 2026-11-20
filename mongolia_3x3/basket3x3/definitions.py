"""Versioned operational labeling policy sent to every inference pass."""
POLICY_VERSION = '3x3-temporal-v1'
POLICY = '''Analyze the entire possession, not just a release frame. Return brief observable
video evidence, never hidden reasoning or self-reported accuracy probabilities.
Use enabled category_definitions for tactics, shot mechanics and moves. Record each
separately. A move can create a shot of any supported mechanical type. A defender
switch or nearby teammate alone does not establish use of a screen.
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
Return local release_interval and outcome_interval separately when observable. Use null for absent intervals. If release is visible only within a plausible interval, leave the exact video_s null.
Identify free throws separately from field goals and exclude waved-off releases. A miss earns zero attempt points even on a two-point attempt. Inspect feet relative to the arc at release, then follow ball flight, rim and subsequent control. A cut can hide the result without hiding location. Keep multiple free throws and putbacks separate. Never infer a play total from one shot unless the scoring sequence is complete.
A missed shot alone does not end control. Keep offensive rebounds and subsequent
attempts together. Describe gaining control and the observable ending (opponent
control, turnover, made basket or period end). A whistle alone need not end control;
include linked free throws where visible. For every possession include ending,
points and completeness when supported. List chronological dribble_sequence with
local timestamps when visible, otherwise null. Use the supplied category definitions.
Check dribble/catch contradictions, links, outcome/points conflicts, possible missing
shots and replay duplicates. These flags are not proof of a replacement label.
Never automatically verify labels or overwrite human decisions. Model agreement is
not independent verification. For competing labels cite observable evidence for each,
or explicitly describe what evidence is missing. Keep indistinguishable labels unknown.
'''
