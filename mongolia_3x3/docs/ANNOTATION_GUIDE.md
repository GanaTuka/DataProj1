# Annotation guide · version 0.1

Scope: selected team's offensive possessions, one women's national-team match at a time.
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
particularly for variable-frame-rate media. Transcode VFR files to CFR before tracking.
Tracking uses original frame index / reported FPS and is intended for CFR footage.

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

A possession can contain multiple actions. Version 0.1 records ONE primary action:
the final identifiable action creating the terminal shot, foul, or turnover.
Write the earlier sequence in notes. Do not claim sequence mining from this label.

- on_ball_screen: a teammate sets a screen affecting the ball handler's defender.
- handoff: close transfer of the ball to a moving teammate as the attacking action.
- cut: off-ball movement into a receiving/scoring opportunity.
- isolation: direct ball-handler attack without a directly involved screen/handoff/cut.
- other: visible action not represented by these labels; describe it.
- unknown: the action cannot be determined; not equivalent to isolation.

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
- pull_up: jump shot following the shooter's dribble.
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
