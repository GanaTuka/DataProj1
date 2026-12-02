## Switch models for unfinished clips

Historical V2 document. For the current runtime see [V2.1 architecture](ARCHITECTURE_V2_1.md).

Use **Model for unfinished clips** to select `gemini-3.1-flash-lite` while retaining the saved job. Changing only `GEMINI_MODEL` previously changed the hashed job identity; the dashboard now explicitly resumes the saved job ID across model changes. Its source, FPS, clip length and overlap must still match. Completed clips are never regenerated. Per-clip `requested_model`, successful `backend_version`, and the existing per-request audit distinguish models across attempts. The model choice is passed explicitly to the SDK rather than changing credentials or global environment variables.

For Poland, keep **20-second clips / 5-second overlap / 4 fps / 300 seconds**. Under **Test one unfinished clip**, choose **135–155 s**, click **Preview test clip (local only)**, then **Test selected clip**. The test sends exactly one request and no boundary checks. Local frames at 135, 140, 145 and 150 seconds showed active court play; this sampling does not verify precise event boundaries. Inspect the new drafts and event clips in the existing editors. If the results look useful, click **Resume analysis** for unattempted clips and **Resume retry** under Retry failed clips for unresolved shorter requests. The preview counts both unattempted clips and planned retry requests, plus the remaining capped boundary budget. Processing is sequential and a **429 pauses the job** with progress retained.

Google documents video input and structured JSON support for [Gemini 3.1 Flash-Lite](https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-lite). Account access, quota and basketball annotation accuracy are not established by local checks or mocks; test manually before committing to the remainder. No live inference is performed just by changing the selector or opening the preview.

## Continue past failed clips and retry gaps

**Resume analysis** now skips both completed and failed clips and processes only unattempted clips. HTTP 504, ReadTimeout and HTTP 503 errors are recorded per interval, and later clips continue sequentially with one SDK attempt each. No failed interval is automatically retried or split. Other errors (such as authentication or invalid local configuration) still stop processing. Saved progress shows failed intervals and any remaining shorter-clip gaps.

Under **Retry failed clips**, select an interval and inspect the request count, original-video ranges, FPS and timeout before clicking **Run retry**. For a timeout on 90–110 seconds, the preview contains exactly three requests: **90–98**, **96–104**, **102–110**. They reuse the match's model, FPS and timeout (for Poland: 4 fps, 300 seconds). A 503-only failure without an existing split previews the original interval as one request. If the same interval previously timed out, its manual retry preview still offers shorter clips even if the latest failure was 503 (as in the saved Poland 90–110 interval). Nothing is sent until the retry button is clicked.

Each shorter request has its own persisted checkpoint under the existing parent clip. **Resume retry** submits only unsuccessful shorter clips, even if the unsuccessful child returned 503; successful siblings are never repeated. The original 90–110 interval becomes completed only after all three children succeed. Results use the existing original-timestamp conversion, overlap matching and human-edit protection, including matches with adjacent completed clips. Uncertain boundaries remain incomplete for editing. Boundary checks remain capped and separate from explicitly previewed retry requests.

Existing jobs and IDs are preserved; no table migration is needed. Child progress is additive JSON in the existing job payload, and original failed requests remain in the audit. Backups still precede each manual run. Live requests are not part of automated tests.

## Analyze a selected match

Select the match in the sidebar. On a fresh dashboard session, controls restore the compatible saved analysis with the most completed clips. Use **Restore saved analysis settings** to return to that checkpoint’s FPS, timeout and window settings after changing controls. This button makes no API request; **Resume analysis** remains a separate manual action. **Analyze match** reads duration from the original local video and processes it sequentially using **20-second clips with 5-second overlap**. No timestamps or evidence notes are required. The request preview lists the source, model, duration, FPS, timeout, initial request count and extra-request cap before submission. FPS and the 120/300-second HTTP timeout are shared with the manual controls.

Start with **Test first 3 clips**: at most three initial generation requests covering the opening 50 seconds (fewer for short videos), then pause. This test makes no extra boundary requests. **Resume analysis** continues the remaining initial clips, then allows at most **2 extra boundary requests** by default. The boundary budget counts failed attempts too; change it under **Advanced · batch settings** (0–5) if needed. Each clip has one SDK attempt and no automatic retries. A timeout/503 is retained as a gap while later clips continue; only the separate manual retry action retries it. Completed clips are not resubmitted. Changing only the timeout preserves progress; changing source/model/FPS/window settings creates a separate plan. Keep the dashboard session open during processing. An interrupted process with a request still marked running is blocked from resubmission until its audit can be checked, to avoid duplicate charges.

Each response is retained in the run audit and valid events save as editable AI drafts after each clip. Overlapping events are matched using stable IDs, time overlap and clipped-boundary continuity; shots within 0.35 seconds are treated as possible duplicates. Multiple possible possession matches are skipped for editing rather than guessed. Boundary flags distinguish observed starts/ends from clip truncation or occlusion. The next overlapping clip is considered before requesting a wider interval around an unresolved event (10 seconds of context on each side, bounded by backend limits). No identical completed interval is resubmitted solely for a boundary check. Missing endpoints remain incomplete and visible in the editor when checks are exhausted or inconclusive.

Only untouched drafts generated by the same batch may have their boundaries extended/recovered automatically, and their IDs stay stable. Any manual edit freezes that row against AI updates. Existing records from earlier work are reused without overwriting their labels or times; shots outside preserved human boundaries are skipped with a reason. Recovered endpoints do not automatically verify labels or assert that all free throws are accounted for. Temporal matching remains a heuristic; inspect ambiguous or occluded events in the editor. Old manual clip controls remain under **Advanced · manual clip analysis**. Existing pending results still have **Save as drafts**, which makes no API request.

Storage adds a `match_analysis_jobs` table for persisted clip plans, attempts, progress and result summaries. An existing database is backed up before this additive migration. JSON exports include these jobs. Generated draft payloads add `ai_boundaries`, `ai_match_job_id` and `ai_saved_revision`; original annotations and IDs are preserved. Source duration is refreshed on explicit submission only, after checking existing record times against it. Every clip keeps the original Gemini output, original-video timestamps, effective FPS/timeout, elapsed time and saved/skipped reports in the existing run audit.

## Direct editable drafts (current normal workflow)

In **Review & annotate**, prepare a local preview and click **Run analysis**. This remains one manual Gemini generation request, with no automatic retry. Valid selected-team, live possessions and shots save immediately as **AI drafts**, never as verified records. Invalid events are skipped with reasons; unclear fields remain unknown and missing points stay blank. The run audit retains the original output, saved counts, reused records and skipped events.

Use the existing possession/shot editors to correct labels, times and shot links, or add missed events. Notes are optional. Select an event to see its original-video clip and Gemini comment. Delete incorrect drafts using **Delete draft**; linked shots must be deleted or relinked first. Deletions are backed up and retained in history, and AI reruns do not resurrect them.

**Save as drafts** imports existing pending event proposals locally without an API call. A matching existing possession is reused unchanged, and valid missing shots attach to it. Reruns preserve all existing records (including human edits); ambiguous overlaps are skipped. AI does not revise an existing record automatically—edit it directly. The old field-review queue and human acceptance forms are no longer part of the normal page; historical review metadata remains intact.

The direct-draft feature itself requires no schema migration (match batch progress adds the table described above): generated record payloads add `ai_generated`, `ai_comment`, `ai_run_id`, `ai_clip_path`, and selected `team`. Existing records and IDs are preserved. Import status `saved_as_draft` and deletion history entries are stored in existing tables. Backups precede analysis saves, pending imports and deletions. The earlier sections below describe the retained legacy review tools.

# Evidence-based annotation and correction

## What is implemented

The existing SQLite/Streamlit architecture keeps tactics, shot mechanics, results
and review decisions separate. Gemini proposes initial events for unannotated games
and corrections for existing possession/shot IDs. Initial proposals remain in a
separate review table until a human confirms that event and its boundaries; creating
a draft leaves labels unknown and field suggestions pending. Nothing is verified
automatically, and duplicate/overlapping events are retained for review rather than
merged. Do not import another match's annotations because it uses the same teams.

Operational definitions are in [ANNOTATION_GUIDE.md](ANNOTATION_GUIDE.md) and the
versioned model policy in `basket3x3/definitions.py` (`3x3-temporal-v1`).

## Launch and use

Install the UI and Gemini extras from the project directory:

```bash
python -m pip install -e ".[app,gemini]"
cp .env.example .env
```

Edit `.env` locally and set `GEMINI_API_KEY` and a current `GEMINI_MODEL` with
video-input and structured-output support. Leave `BASKET3X3_BACKEND` as
`basket3x3.backends.gemini:create_backend`. The adapter reads configuration at app
startup, and shell environment values take precedence. Never paste a key into chat
or commit `.env`. API-key setup: [Google AI Studio](https://aistudio.google.com/apikey).
The account/project must have Gemini API access and quota; API usage can incur charges.

Launch:

```bash
python -m streamlit run app.py
```

For Windows PowerShell, use `python -m pip install -e ".[app,gemini]"`,
`Copy-Item .env.example .env`, edit it with `notepad .env`, then launch with
`python -m streamlit run app.py` from the project directory.

1. Select `MGL_VS_POL_WOMEN_2025_SEMIFINAL`. The registered video is local;
   the roster is pending, so player identity remains unknown.
2. In **Gemini pilot — preview before sending**, leave the interval at **120–132**
   seconds for the prepared Poland clip. Choose a current video-capable model in
   `.env`. **Prepare pilot preview** extracts the clip locally and displays the
   model, original interval, local interval, file size and SHA-256 before sending.
3. Inspect the preview, then click **Run pilot** yourself. It sends one
   `generate_content` request with retries disabled. It may incur API charges.
   The readiness check does not contact Google, and no request is sent on app start.
4. Since Poland currently has no annotations, the pilot uses initial-event mode.
   Review proposed possession and shot events. Confirm each event and its bounds
   from the original video; the resulting draft contains unknown labels and
   separate pending field suggestions. Create a possession draft before its shot.
   Then review each tactic/mechanics suggestion under **Field-level review**.
5. For later corrections, make a fresh preview on an annotated interval. Existing
   human labels are never overwritten by the pilot; review and accept individual
   suggestions through the existing field-level controls.
6. Use **Previous unresolved / Next unresolved**. Play the contextual clip;
   controls include slow playback and frame stepping. Indexed original-frame
   controls are also available. All evidence timestamps refer to the original file.
5. Choose a field. Inspect the current label, suggestion, evidence interval,
   competing label and uncertainty. **Accept**, **Edit field**, **Reject**, or
   **Keep unknown** requires an explicit human motion-review attestation.
   Confirmation applies only to that field. Unknown remains unresolved. Edits to
   other fields do not erase an unchanged field's confirmation; stale suggestions
   require a rerun or explicit human edit. Conflicting zone/value changes may need
   one coordinated save in the existing shot editor.
8. Validation flags remain visible before export. They indicate problems to inspect,
   not proof of a correct replacement. An outcome inconsistency can block export
   until reviewed. Missing-shot flags never create an attempt. Possession points
   include free throws; they are not forced to equal one shot's value.

Frame timestamps use decoded frame index / reported FPS. Use a constant-frame-rate
source; VFR presentation timestamps are not implemented. Dense sampling is not a
correctness guarantee. Histograms flag possible visual cuts, not confirmed replays.
Set `live_status` and `replay_of` only with evidence. Explicit replay annotations
are excluded from summaries; uncertain replay status remains a review flag.

## Additive schema migration and preservation

No existing annotation payloads or original CSV files are rewritten on opening.
The pre-change local database and CSVs were backed up under
`outputs/backups/20261106T201126782923Z/`; a further backup preceded Poland
registration under `outputs/backups/20261106T201918478023Z/`. Both directories are
local, ignored by git. The first also contains pre-change source files.

| Field | Compatibility policy |
| --- | --- |
| `action` | Legacy value retained verbatim. No relabeling or category remapping. |
| `primary_action` | New possession field. If absent, readers use legacy `action`. Once explicitly reviewed, this field takes precedence; legacy `action` remains unchanged. |
| `shot_type` | Existing categories unchanged. `pull_up` and `catch_and_shoot` remain shot mechanics. |
| `dribble_move` | New on both possessions and shots: `unknown`, `pull_back_dribble`, `step_back`, `other`. A pull-back without a shot can be recorded on the possession. |
| `action_sequence` | Chronological descriptive text on the possession, ideally with original-file timestamps; preserves earlier screens/resets. Existing notes remain intact. |
| `ending`, `result` | Existing independent possession/shot fields. |
| `live_status`, `replay_of` | Optional review fields for live/replay/interruption status and an original event ID. Blank replay link is not proof of live play. |
| `score_before`, `score_after` | Optional observed selected-team scoreboard readings on a possession. Blank unless readable. Mismatches with points create review flags. |
| `complete` | `true`, `false`, or null. A blank CSV value remains null, not false. |

CSV exports include the new columns plus original fields. Imports accept legacy
headers. Missing optional fields and explicit defaults are compared compatibly;
conflicting labels are never overwritten. Unsupported legacy categories are retained
in their source files and reported as validation errors, never silently converted.

SQLite adds `analysis_runs`, `reference_examples` and `suggestion_events` tables.
The existing suggestions and field-review tables remain compatible. AI suggestions
include original value, suggested value, field, evidence times, concise observation,
alternative, uncertainty, backend version, UTC timestamp, run ID and pass number.
They always have `needs_review=true`. Field states distinguish pending AI suggestions,
`human_accepted`, `human_edited`, current-label `confirmed`, and unresolved/kept unknown.
Rejections and edits are audited. Match JSON/review metadata include full field and
suggestion decision history; current CSV labels remain separate from suggestions.
The existing record revision/history table preserves original annotation versions.

## Gemini backend and request limits

The configured adapter is `basket3x3.backends.gemini:create_backend`. It uses the
official `google-genai` Python SDK, `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) and the
required `GEMINI_MODEL` environment variable. Model selection is configurable; use
the [current Gemini model catalog](https://ai.google.dev/gemini-api/docs/models) and
choose a model that supports both **video input** and **structured outputs**. The
current catalog documents `gemini-3.8-flash` with both capabilities; access and quota
still depend on your project. Do not rely on a stale copied model ID.

The SDK receives actual MP4 bytes plus `VideoMetadata(fps=...)` and a JSON response
schema. The adapter keeps the model's clip-relative timestamps and converts all
numeric boundaries/evidence times to original-file seconds by adding the submitted
clip start. The prompt states both time bases. Adapter response parsing is checked
again against IDs, labels, evidence windows, boundaries and existing records before
storage. Provider errors are sanitized; keys and raw exception strings are never
written to logs. Readiness only checks local settings and installed packages, not
network access, model availability, key validity, billing or quota.

`GEMINI_VIDEO_FPS` defaults to 8. The **Pilot video sampling (fps)** control can
override it per pilot (0.1–24), including 4 or 8 fps. Changing FPS invalidates the
prepared preview; prepare it again before running. Preview, run audit and executed
call details show `effective_video_fps`, the value passed to `VideoMetadata.fps`.
For the next Poland pilot set start **10**, end **23**, and sampling **4** fps,
then prepare the preview and launch manually. Higher sampling can raise input token usage.
The adapter explicitly sets `HttpOptions.timeout=120000`, measured in milliseconds
by the SDK: **120 seconds (2 minutes)** per request. This is an HTTP request timeout,
not a guarantee that provider processing or billing stops at exactly two minutes.
`request_timeout_ms` is shown in preview and new run audits. SDK `attempts=1`
means the original request only, with no automatic retries. `GEMINI_MAX_VIDEO_SECONDS` defaults to 60. Clips above the
14 MB inline limit are rejected before a request; the pilot does not silently upload,
truncate or resample media. The run uses one candidate, disables automatic function
calling and sets SDK retries to one attempt total (the original call only). Errors,
JSON parse failures and output truncation do not trigger repair requests. An explicit
manual retry after a failed run warns that the failed request may have been billed.
A submitted/running/completed pilot with the same media, mode, model and annotations
is protected from duplicate submission. A running request left by a stopped app stays
blocked because its billing outcome may be unknown.

Model response timestamps inside free-text evidence/action-sequence strings must
already say **original-file seconds**; the SDK adapter converts numeric timestamp
fields only. Evidence notes must be brief, observable descriptions. Ambiguous labels
must be `unknown` (or null for numeric values), with a reason. Suggestions always have
`needs_review=true` and remain pending.

The normal correction button may run the established two-pass workflow. For a bounded
single-request trial use **Run pilot**, which calls only one model generation request
and does not invoke that second pass. The user's button click is required; opening or
refreshing the dashboard never calls Gemini.

The official SDK instructions use `google-genai` (`from google import genai`) and
`GenerateContentConfig(response_mime_type="application/json", response_json_schema=...)`.
See the [SDK docs](https://googleapis.github.io/python-genai/), [video input and
frame-rate docs](https://ai.google.dev/gemini-api/docs/generate-content/video-understanding),
[structured output](https://ai.google.dev/gemini-api/docs/structured-output),
[authentication](https://ai.google.dev/gemini-api/docs/api-key), [model catalog](https://ai.google.dev/gemini-api/docs/models), and
[pricing](https://ai.google.dev/gemini-api/docs/pricing). At the time this guide was
checked, the official catalog lists `gemini-3.8-flash` as video-capable with structured
outputs. Its Standard paid tier lists $0.75 / 1M input tokens and $3.75 / 1M output
tokens through December 31, 2026, with higher rates starting January 1, 2027. Eligible
models/projects may have free-tier quotas. Actual pilot cost depends on sampled video,
model, output and account tier; the app does not estimate a charge or add a spend cap.


## Human evaluation

Use **Human reference set and accuracy evaluation** to select record/field pairs,
a case, independent human label and evidence interval. Cases include isolation,
screen use, screen then reset, pull-up, step-back, pull-back without a shot,
catch-and-shoot and occlusion. Prediction selection is a snapshot from a completed
backend run, frozen once the reference is saved. References are not passed to models.
If you collect references without predictions, they are counted as unscored and are
not later attached to cherry-picked predictions; collect a fresh evaluation set.

Keep `tuning` and `held_out` separate. Whole-game separation is the default and is
enforced across references. For a one-game pilot you may deliberately choose
possession-level separation; no possession can belong to both splits. This is
exploratory and does not establish generalization to another game. Never tune on
held-out labels; software cannot detect tuning done outside this project.

Reports show per-field/class support, prediction counts, precision, recall, a
human-label-by-prediction confusion matrix, unknown fraction and missing-prediction
counts. Empty denominators are null, not zero. Backend versions are reported; use
consistent versions for a meaningful benchmark. No real accuracy numbers are
reported until human references and executed predictions exist. Automatic acceptance
is not implemented, so it cannot be enabled without a separately evaluated change.

## CLI and checks

```bash
python -m basket3x3.cli evaluate --split held_out
python -m basket3x3.cli validate MGL_VS_POL_WOMEN_2025_SEMIFINAL
python -m unittest discover -s tests -v
```

`prepare-media` executes extraction only. `--event` is a sampling anchor supplied by
the operator, not a detected basketball event. Use a fresh output directory. Tests
use explicitly synthetic fake backend responses; test success is not model accuracy.

## Failure diagnostics

Pilot audits and the dashboard's **Executed call details** retain sanitized exception
class, HTTP status (when one exists), provider status code (for example
`INVALID_ARGUMENT`), and the failing stage. Transport exceptions may have no HTTP
status because no response arrived. Chained exceptions retain class names only.
Raw provider messages, response bodies, request text, headers and URLs are excluded
because they may echo keys or media contents. Older runs containing only a generic
error cannot be reconstructed from these newer diagnostics. A metadata lookup tests
current connectivity and model access; it does not validate a video request's schema,
sampling settings, generation quota or content handling.

Pilot HTTP timeout: choose 120 seconds (default) or 300 seconds in the dashboard. Changing it requires a fresh local preview. The SDK receives milliseconds (120000 or 300000). Preview and executed-call audits show the effective timeout and FPS; run and call audits record elapsed seconds on success and failure. A timeout change does not bypass duplicate-submission protection. Submission stays manual, with one SDK attempt and no automatic retry.

## Review saved results

Select the match and open **Event review**. **Recover saved suggestions** reads
saved responses locally. It associates evidence by stable event ID or a recorded
reuse mapping, and leaves annotations at their existing revisions. An AI column
can show a candidate even when truncated footage or ambiguity kept its applicable
value unknown. Expand the evidence under the player to see both values and their
timestamps. A blank AI cell means there is no pending suggestion for that field.

The table groups shots under their possession. Select a row to watch the original
possession plus three seconds on either side. Edit cells and choose **Save table
edits**, or use **Apply selected suggestions** for supported, resolved fields.
Use the detailed editor to add or delete events. Points stay blank until known.

**Improve incomplete results → Prepare improvement plan locally** checks the saved responses first. The dashboard then previews targeted requests for checked possessions
(or unresolved events in the current filter). It uses the model, FPS and timeout
from Video analysis. Each request includes ten seconds of surrounding footage
when available. Completed targeted requests are reused while the source, target
revision, linked shot revisions, model, sampling and category version match.
Choose **Run targeted analysis** to send the displayed batch. A failed request
stops the batch and retains earlier results. Review wider-context suggestions
before applying boundary changes. The full-match resume and boundary budget
remain in **Video analysis**.

### Storage and vocabulary

Settings → Label categories stores enabled flags and descriptions in an additive
SQLite table. Category identifiers are stable. Historical records retain disabled
labels. New pilot audits include the enabled definitions and their content hash.
The existing `step_back` field value is preserved. A possession can also carry
`dribble_sequence`, a chronological list of objects with `move` and original
`video_s` (nullable). CSV exports encode structured metadata as JSON.
`primary_action` is authoritative. Older rows can supply `action` when the
canonical field is absent. Saving a possession synchronizes both names and keeps
any conflicting old value in `legacy_action`. Existing history is retained.

## Plays and scoring

The first tab groups all counted attempts under their possession. Play numbers
use the possession's first history entry and stay fixed when the chronology
changes. The internal possession and attempt IDs are included in JSON, CSV and
tracking manifests. Select a row, replay its original footage, edit the shot
and choose **Save play**. **Undo last save** checks the affected revisions.
An independently observed play total can be entered or cleared separately.
An open total can coexist with known points from linked shots. Free throws
and field goals have separate percentage denominators. Excluded duplicates,
replays and waved-off releases do not contribute.

For an unclear release, open **Check shot location and outcome**. A local search
checks saved evidence before submission. The first interval includes three
seconds before and six seconds after the estimated release bounds. Each budgeted
extension adds six seconds after the release, clipped to the source and backend
limits. A terminal response, sufficient evidence or a provider failure stops
the batch. Successful intervals remain cached. Source, model, taxonomy and
release identity are part of the cache key.

### Tracking handoff

In **Reports & export → Tracking dataset · original frames**, prepare and download
a version 1 manifest. Select an attempt and extract a four-frame sample. The
manifest records the source hash, stream time base, dimensions, decoded PTS and
identity transform. Null segment, release interval or outcome interval means it
has not been established. The flight, rim and background filenames describe
sampling targets. Inspect the images before using them as examples.

Keep boxes in the separate boxes.json file. Use original-pixel xyxy coordinates
and the classes player, ball or rim. Unlabeled frames have not been checked.
Reviewed empty frames are explicit negatives. Model proposals require review
before becoming reviewed boxes. Track identity is the tuple of tracking run,
continuous camera segment and track ID. Jersey identity requires separate
evidence. The match-level split is assigned before frame sampling. No training
is performed during collection.
