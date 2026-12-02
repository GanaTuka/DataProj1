# Annotation guide · version 0.2

Historical V2 document. For the current runtime see [V2.1 architecture](ARCHITECTURE_V2_1.md).

Scope: selected team's offensive possessions, one national-team match at a time.
Record actual roster identity from a reliable match source. Never assume a track ID
or shirt color proves identity. Label unclear shooters `unknown`.

## Before labeling

1. Obtain a permitted local copy. Prefer constant-frame-rate H.264 MP4.
2. Audit whether all six players, court markings, ball and clock are visible.
3. Register the game, selected team, opponent, roster, source and local file.
4. Read these operational definitions with a coach or second annotator.
5. Label one pilot match and revise ambiguous definitions before scaling up.

## Timestamps and duplicates

All numeric timestamps are seconds from the start of the FILE, including introductions,
timeouts and replays. The displayed game clock is a separate optional string.
Log a real event only once; do not log its replay as a new attempt.
The video player does not automatically populate the annotation form's timestamp.
Use VLC or the frame preview to confirm release. OpenCV frame seeking is approximate,
particularly for variable-frame-rate media. Use decoded presentation timestamps for frame exports and tracker alignment. Keep the original file as the timing reference.

## Possession definition (project convention)

Start when the selected team gains control or receives a live check-ball.
End when the opponent gains control, the selected team makes a basket that gives
control to the opponent, or the period ends. Include the required clearing phase.
Keep offensive rebounds, fouls with retained control, and out-of-bounds restarts
with the same controlling team in the same possession. Include resulting free throws
before marking points and completeness. Retained possession following special fouls
stays in this sequence. Annotate unusual cases in notes; ask a coach if unclear.
This is a reproducible project convention, not a claim to reproduce all official
box-score possession conventions. Do not mix it with formula-estimated possessions.

`complete`: all relevant action and resulting points were observable. If a replay
hides live play, mark incomplete. Do not invent the missing action.
`points`: total observed points including linked free throws, not just field goals.
`ending`: made_basket, defensive_rebound, turnover, period_end, other, or unknown.
For a scoreless foul/violation that transfers control, use turnover if appropriate
to the team's agreed coding convention; otherwise other and explain.

## Primary action

Use `primary_action` for the action directly creating the final shot or decisive
advantage. Legacy `action` is preserved and read only as a fallback. Keep a
chronological `action_sequence` with timestamps so a single label does not erase
an earlier screen, reset or retreat dribble.

- `isolation`: individual attack during the shot/advantage-creating phase without
  a teammate screen directly creating that advantage. Ball ownership, long
  dribbling or no screen visible in one frame are insufficient.
- `on_ball_screen`: a teammate establishes screening position in the on-ball
  defender's path and the handler uses it for an advantage. Contact is optional.
  A nearby teammate or a switch alone is insufficient evidence.
- `handoff`, `cut`, `other`: existing supported tactics remain available. Preserve
  the original label; do not silently translate unsupported categories.
- `unknown`: required movement is obscured, between frames or otherwise ambiguous.

Screen then immediate pull-up means `on_ball_screen` plus `pull_up`. An isolated
attack then pull-up means `isolation` plus `pull_up` when the full motion supports
both. Screen then recovered defense, clear reset and independent attack may be
`isolation` only if the reset and attack are visible; preserve the earlier screen
in `action_sequence`. Screen, switch, immediate attack preserves screen involvement;
flag ambiguous primary-action choices for review.

`dribble_move` is independent of shot type and can be stored on possessions too:

- `step_back`: visible backward step/hop creates separation before the shot.
  Camera movement, an in-air fadeaway and a retreating defender do not establish it.
- `pull_back_dribble`: the handler retreats while keeping the dribble alive,
  creating space or resetting. It need not involve a shot. An isolated retreat
  followed by a renewed drive can retain `isolation`; label the actual finish
  separately.
- `other`, `unknown`: preserve unsupported motion descriptions or missing evidence.

A step-back can also be a pull-up jumper. Never force these into exclusive labels.
Review the whole possession with temporal context; a release frame cannot establish
screen use or isolation. Required movements missed by sampling must stay unknown.

## Field-goal attempt

Record release time, shooter, shot value, type, zone, pressure and outcome.
Free throws are NOT rows in this table. Shots on fouls may require official scoring
judgment: do not count a missed fouled attempt that is not an official FGA. Review
uncertain attempts before verifying. Record disallowed shots as excluded.

- near_basket: layup/dunk or other close finish in the restricted-area region.
- inside_arc: other attempt inside the 2-point arc.
- outside_arc: beyond the arc, worth two points.
- unknown: location unclear; verify value separately or keep the entire shot draft.
- catch_and_shoot: jump shot following a catch with no intervening dribble.
- pull_up: visible dribble -> gather -> upward shooting motion -> release. A complete stop or same-position landing is unnecessary.
- layup: close running finish; use other for dunks, hooks or unsupported categories.

Pressure is an observational category, not a metric distance:
- open: no visible defender actively challenging the release.
- contested: visible nearby defender actively challenging the release.
- heavily_contested: release visibly crowded/obstructed by a very close active contest.
- unknown: view does not support a decision.

These pressure definitions are provisional; calibrate with example clips and a coach.
Do not claim distance in meters from this label or uncalibrated screen coordinates.

## Review and corrections

Drafts are excluded from statistics. Verify only after reviewing evidence.
Verified may still contain an explicitly unknown outcome: it is reported as unknown,
not counted in the FG% denominator. Excluded records remain in the database and audit
history. To correct a record, select its ID in the editor and save the revision.
Exclude a possession to suppress all its shots from shooting summaries.
Possession efficiency requires verified + complete + known points.
Shooting summaries can use a verified shot from an incomplete possession.

Independently double-label a sample (e.g., 20%) using a separate database and align
by event timestamps. Measure categorical agreement and timestamp differences.
This starter does not yet implement inter-rater statistics automatically.

## Interpretation

Always show counts. Wilson intervals are simple descriptive binomial intervals;
they do not account for within-game dependence or opponent effects. Use game-level
resampling or hierarchical methods in a later research analysis. Split evaluation
by whole game, not randomly by adjacent frames. No causal claims from these summaries.

Implementation, schema migration and evaluation: [ACCURACY_WORKFLOW.md](ACCURACY_WORKFLOW.md).

## Continuous passage review

Select a passage before opening predictions. Include opponent control, missed attempts, offensive rebounds, dead balls and empty footage. A missed shot followed by an offensive rebound and a second attempt stays in one possession. Link free throws to the originating possession only when the foul and sequence can be established. A cut, timeout or processing boundary alone cannot establish team control or a possession end. Mark the boundary incomplete if the footage cannot resolve it.

Use Review for canonical corrections. Local court candidates, OCR plateaus and colored jerseys have distinct sources and cannot independently verify an attack. Keep the score update, release and outcome timestamps separate. Preserve conflicting observations when correcting a label.
