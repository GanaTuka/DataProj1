# Data and provenance

Historical V2 document. For the current runtime see [V2.1 architecture](ARCHITECTURE_V2_1.md).

```mermaid
erDiagram
 MATCH ||--o{ POSSESSION : contains
 POSSESSION ||--o{ ATTEMPT : links
 MATCH ||--o{ SCENE_WINDOW : checkpoints
 MATCH ||--o{ ANALYSIS_RUN : audits
 ATTEMPT ||--o{ OBSERVATION : receives
 POSSESSION ||--o{ REVISION : retains
 ATTEMPT ||--o{ REVISION : retains
```

Possessions and attempts share the records table and are keyed by match, kind and immutable ID. The readable Play ID derives from the earliest possession history entry. A team possession can contain zero, one or several attempts. Live status, control, shot mechanics, primary tactic, action sequence and shooter have independent evidence requirements.

The additive scene_windows_v1 table is keyed by configuration-derived job and window index. Each row contains a match, start/end, planned count, serialized configuration, status, elapsed time and cut observations. All times refer to the original video. Writes are atomic per window. A successful checkpoint survives a later failed re-execution. Jobs without any saved windows have no reported coverage.

Analysis runs retain provider output, offline scoring/attempt links, local scoreboard samples, court-view proposals and independent passage snapshots. The selected team's and opponent's kit colors are optional game metadata. Track IDs are scoped to run and camera segment. Alternative kit hypotheses remain unassigned when both pass the voting threshold.

Canonical event fields are written by existing validated editors and optional draft ingestion. Local camera, court and scoreboard stages have no event writer. Derived evidence joins are read-only. Suggestions, source runs, human notes and revision history remain separate. A known made shot inside an incomplete play contributes known points while the whole-play total can remain open.

The migration first performs and integrity-checks a SQLite backup for an existing pre-V2 database. Opening the database repeatedly does not duplicate tables or observations. Old snapshots remain readable. Match JSON includes camera checkpoints; canonical CSV layouts retain their stable identifiers.

## Offline transition exchange

Analyze accepts a version 1 JSON object with match_id, source_sha256, provider and observations. Each observation has a stable id, kind, original time_s and a short observable note. A gain_control includes team. A release, free_throw_release and outcome share an explicit attempt_id. An outcome adds result. End control adds an observed ending. Other kinds are loose_ball, dead_ball, offensive_rebound, cut and replay. Supply live_status=replay for observations from a repeat. Use a new ID for every distinct free throw or putback.

The reducer carries retained control across rebounds and loose balls, stores outcomes separately from releases, ends observed control on an opponent gain, and leaves control incomplete across camera cuts. Outcomes after a cut can join a prior release only via the explicit attempt ID. Conflicting outcomes remain unknown. Imported evidence and derived candidates are separate from editable canonical records. Idempotent imports require the same match, source hash and payload. These inputs currently require an observer; the reducer itself does not detect control from pixels.
