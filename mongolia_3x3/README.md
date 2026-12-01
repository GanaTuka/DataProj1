# Mongolia 3×3 · Match Video Analytics

A runnable local code base for manually verified shooting and offensive-possession
analysis, with optional YOLO person tracking.
Designed to start conservatively on an i7-13620H, RTX 3050 Laptop 6 GB and 16 GB RAM.
No real matches, athletes, pretrained weights or national-team statistics are bundled.

## V2 match workflow

Choose a match in the sidebar. **Analyze** scans original footage locally, proposes camera intervals, reads a configured scoreboard passage and runs optional player tracking. **Review** connects the video, possessions, attempts and competing observations. **Analytics** reports qualified statistics and scoring evidence. **Dataset** exports stable event IDs and supports blind annotation of continuous passages.

Install FFmpeg for video stages. On Ubuntu, optional local scoreboard reading uses `sudo apt install tesseract-ocr tesseract-ocr-eng`. Install tracking with `python -m pip install -e '.[app,tracking]'` and use existing local weights. GPU is optional. Gemini setup is separate.

See the [architecture audit](docs/ARCHITECTURE_V2.md), [processing guide](docs/PROCESSING_PIPELINE.md), [data model](docs/DATA_MODEL.md), [evaluation protocol](docs/EVALUATION_PROTOCOL.md) and [research milestones](docs/DEVELOPMENT_ROADMAP.md).

## What works

- Register a local video, provenance, match and actual selected-team roster.
- Inspect video dimensions, FPS and duration; preview frames and optionally playback.
- Create/edit possessions and field-goal events through Streamlit forms.
- Validate references, time ranges, roster entries, shot value and court zone.
- Keep draft/verified/excluded statuses, revisions and an append-only audit history.
- Calculate made/attempted counts, unknown results, FG%, field-goal points per attempt,
  descriptive Wilson intervals, and points per complete verified possession by action.
- Export current events as CSV and JSON; keep all state in local SQLite.
- Run optional person tracking on a continuous camera segment and save CSV,
  one annotated preview image and runtime metadata. It does not fill event labels.

## Gemini match annotation

With the Gemini backend configured, open **Analyze → Optional Gemini analysis**, choose FPS and timeout, and click **Test first 3 clips** or **Analyze match**. The dashboard reads the video duration and previews the request count for 20-second clips with 5-second overlap. It saves editable AI drafts and progress after each clip; **Resume analysis** continues after a failure without repeating completed clips. Extra boundary checks are capped at 2 by default. Requests remain manual and may incur API charges.

Correct labels, timestamps and shot links in the existing editors. Existing human edits are preserved. Manual clip controls are under **Advanced**; **Save as drafts** imports pending results without another API call. See [the workflow guide](docs/ACCURACY_WORKFLOW.md) for setup, boundary matching, limitations and audit details.

## Ubuntu quick start

Extract the ZIP, then open a terminal INSIDE the `mongolia_3x3` directory.
Use Python 3.10 or newer (3.11/3.12 recommended). If venv support is missing, install
your distribution's matching python3-venv package first.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[app]'
streamlit run app.py --server.address 127.0.0.1
```

Open the local URL printed by Streamlit (normally http://localhost:8501).
Select "Register a local match" to begin real work. The app never downloads a match.
Do not start by registering a highlight reel.

## Windows quick start (PowerShell or Command Prompt)

Install Python 3.10 or newer (3.11/3.12 recommended), including the Python
launcher. Extract or clone the project, then open a terminal in the
`mongolia_3x3` folder containing `app.py` and `pyproject.toml`.
For example, use `cd "C:\Users\YourName\Downloads\mongolia_3x3_starter\mongolia_3x3"`.

The following commands work in both PowerShell and Command Prompt. They call the
virtual environment directly, so activation and PowerShell execution-policy
changes are unnecessary:

```text
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -e ".[app]"
.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1
```

Open http://127.0.0.1:8501 in your browser. Keep the terminal open while using the
dashboard; press **Ctrl+C** there to stop it. To analyze a
match, register the local video and verified roster in the dashboard. Use a
Windows video path, such as `C:\Users\YourName\Videos\match.mp4`; paths saved on
another computer must point to a file on this computer.

To start the dashboard again later, open a terminal in the same project folder
and run only:

```text
.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1
```

If `py` is unavailable but `python --version` reports Python 3.10 or newer, use
`python -m venv .venv` for the first command. Create a new `.venv` on Windows rather
than copying a Linux virtual environment. If port 8501 is occupied, append
`--server.port 8502` and open http://127.0.0.1:8502.

For continuous second-pass clips, install FFmpeg separately, add its `bin` folder
to Windows PATH, reopen the terminal, and check `ffmpeg -version`. CUDA is not
required for the annotation dashboard; see the optional tracking section for GPU
setup.


## First real match

1. Obtain an authorized full game of Mongolia's women's national team.
2. Keep the file locally, e.g. `data/videos/mongolia_vs_opponent.mp4`.
3. Register its path, source URL, opponent and verified roster in the app.
4. Read [the annotation guide](docs/ANNOTATION_GUIDE.md).
5. Create a possession (`p001`), enter start/end FILE times, action, outcome and points.
6. Add its shot (`s001`) linked to `p001`; confirm shooter, release time and result.
7. Review and set appropriate records to verified. Check Analysis, then export.

The form does not read the browser player's current time automatically. Enter time
explicitly. Large video playback may consume RAM; the default keeps playback hidden.
For full games, VLC alongside the app is often the lighter review workflow.
If playback fails while frames work, use an H.264 MP4 copy.

You can transcode with FFmpeg (install separately), preserving the original:

```bash
ffmpeg -i original.mp4 -vf fps=30 -c:v libx264 -crf 20 -c:a aac review_cfr.mp4
```

Register and annotate the same review file used for tracking. Do not switch to a
trimmed file after annotation; that changes the timestamp origin.

## CLI and Jupyter use

Run commands from the project directory with the virtual environment active.

```bash
python -m basket3x3.cli inspect data/videos/mongolia_vs_opponent.mp4
python -m basket3x3.cli games
python -m basket3x3.cli report MGL_VS_POL_WOMEN_2025_SEMIFINAL
python -m basket3x3.cli export MGL_VS_POL_WOMEN_2025_SEMIFINAL --out outputs/poland_export
python -m unittest discover -s tests -v
```

Exports refuse to replace an existing `game.json`; use a new output directory.
For an alternate database put the option BEFORE the subcommand:
`python -m basket3x3.cli --db data/pilot.sqlite init`.
For the app set `BASKET3X3_DB=data/pilot.sqlite` in the shell before running Streamlit.

From a notebook opened in the project directory, with this environment selected:

```python
from basket3x3.store import Store
from basket3x3.analytics import shot_summary, tactic_summary
import pandas as pd

store = Store('data/project.sqlite')
try:
    print(store.games())
    game_id = 'MGL_VS_POL_WOMEN_2025_SEMIFINAL'  # replace with your real match ID
    shots = store.records(game_id, 'shot')
    possessions = store.records(game_id, 'possession')
    shooting_df = pd.DataFrame(shot_summary(shots, possessions, 'player'))
    tactics_df = pd.DataFrame(tactic_summary(possessions))
finally:
    store.close()
display(shooting_df)
display(tactics_df)
```

## Optional NVIDIA tracking

The annotation dashboard and statistics do not need CUDA.
For tracking, first check your driver with `nvidia-smi`. Use the official PyTorch
installer selector at https://pytorch.org/get-started/locally/ to install a CUDA
build compatible with your driver, OS and Python. Do not assume an installed
NVIDIA GPU means your current PyTorch build supports CUDA.

```bash
python -m pip install -e '.[tracking]'
python -c "import torch; print('CUDA:', torch.cuda.is_available()); print(torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU only')"
python -m basket3x3.cli track data/videos/mongolia_vs_opponent.mp4 --start 60 --seconds 30 --device auto --imgsz 640
```

Choose a 30-second segment with NO camera cuts or replays. This is a proposed
benchmark, not a measured performance promise on your laptop. Default: YOLO11 nano,
one frame at a time, ByteTrack, persons only, no full-video frame buffering.
The initial run may download model weights and tracker dependencies using the internet.
After setup/weights are cached, local processing can work offline.
If GPU memory runs out, close other GPU applications, try `--imgsz 480`, or
`--device cpu`. Lower resolution may reduce detection quality.

Output per run in `outputs/tracking/run_...`:
- `tracks.csv`: segment ID, original frame, video time, temporary track ID, confidence, pixel box.
- `preview.jpg`: first processed frame with detector output.
- `run.json`: source metadata, selected settings, package versions, processing time and status.

All detected people are candidates: referees, benches and spectators may appear.
Temporary track IDs must not be presented as athlete identities or unique player counts.
Start a separate run after each camera cut; no automatic shot-boundary detection is included.
Coordinates are image pixels, not court meters. No ball, hoop, shot recognition,
jersey recognition, automatic tactics, 3D pose, or technique rating is implemented.
The tracking output is intentionally separate from verified basketball event tables.

## Analysis scope and storage

This version analyzes ONE selected team's offense in ONE selected match at a time.
It supports multiple match registrations but does not pool games automatically.
All games are held in `data/project.sqlite`. Back up this file with the app closed;
JSON/CSV contain current records, not full edit history. Record updates use revision
checks to avoid overwriting concurrent edits. There is no hard-delete interface:
set a record to excluded to retain its history.

Do not rename/move a registered video without updating the game metadata via a
careful database migration; a path-edit UI is not included in v0.1. Keep stable paths.
No login or multi-user deployment is configured. Use the localhost address as above.

Review [docs/ANNOTATION_GUIDE.md](docs/ANNOTATION_GUIDE.md) before comparing players.
Field-goal points/attempt excludes free throws; possession points include manually
entered free throws. Unknown outcomes are reported separately. Small samples and
opponent differences prevent simple "good/bad player" conclusions.

## Code map

| File | Purpose |
|---|---|
| `app.py` | Video review, annotation forms, dashboard and downloads |
| `basket3x3/schema.py` | Shared labels and validation |
| `basket3x3/store.py` | SQLite, linked records, revisions and audit history |
| `basket3x3/analytics.py` | Verified shot and possession summaries |
| `basket3x3/video.py` | Video inspection and frame preview |
| `basket3x3/tracking.py` | Optional bounded person tracking |
| `basket3x3/cli.py` | Inspection, reports, exports and tracking commands |
| `tests/test_core.py` | Metrics and data-integrity tests |

Dependency ranges are declared in pyproject.toml; this is not a fully locked GPU
environment. After installation succeeds on your machine, capture it with
`python -m pip freeze > environment-lock.txt`. Keep raw videos and weights out of git.

## Next milestones

1. Audit three full women's games and manually label one pilot match.
2. Independently review a subset with a second annotator/coach.
3. Benchmark 30-second tracking clips and inspect identity switches and missed players.
4. Add court calibration, track-to-player review, and scene-cut handling.
5. Evaluate shot-event proposals against manually labeled held-out games.
6. Add multi-game comparisons only after consistent labels and sufficient counts.

## Primary references

- Ultralytics tracking API: https://docs.ultralytics.com/modes/track/
- Streamlit video API: https://docs.streamlit.io/develop/api-reference/media/st.video
- PyTorch installation: https://pytorch.org/get-started/locally/
- TrackID3x3 dataset and research baseline: https://github.com/open-starlab/TrackID3x3
- FIBA 3x3 rules: https://fiba3x3.com/en/rules.html

Ultralytics/model weights and other dependencies retain their own license terms.
Check these before redistribution or commercial deployment. No third-party code,
match footage or model weights are redistributed in this archive.


## Second-pass review

The **Review & annotate** tab now starts with a time-ordered review queue and a
**Next unresolved** button. It flags blank/unknown labels, incomplete possessions,
fields awaiting second-pass confirmation, pending proposals, validation problems,
and suspected missing shots. Suspected missing shots are possessions ending in
`defensive_rebound` or `made_basket` without an active linked shot. These flags
never create an attempt. Add an attempt through the existing editor only after
observing it in the original video.

Open **Use existing possession and shot CSVs** to validate/import the existing
exports. Intake backs up both CSVs and the database under `outputs/backups/`,
preserves literal IDs (including leading zeroes), keeps blank points as null,
skips identical records, and rejects conflicts instead of overwriting labels.
Imports are atomic. Invalid files produce a report and do not alter annotations.
The original CSVs are never rewritten. Resolve label conflicts through the editor.

For the selected queue item, **Play continuous review clip** decodes the entire
possession plus three seconds before and after, clamped to the file boundaries.
FFmpeg must be installed locally. Clips are cached in `outputs/review_clips/` and
can be deleted to reclaim disk space. Playback includes 0.25×/0.5×/0.75×/1× speed,
one-frame browser seeks, and an original-file timestamp display. Browser seeks
can vary by codec; **Original-video frame stepping** decodes indexed source
frames through OpenCV. Source frame times use frame index / reported FPS; use a
constant-frame-rate source for reliable frame times. Do not replace the registered
source with a trimmed or transcoded file after annotating.

Under **Gemini pilot — preview before sending**, review the clip and model before
submitting a single video generation request. `google-genai` reads the local
`GEMINI_API_KEY` and configurable `GEMINI_MODEL`. Initial event proposals remain
pending; human confirmation creates drafts with separate field suggestions. No
suggestion is automatically accepted or verified. Setup, cost, model, and pilot
instructions are in [the accuracy workflow](docs/ACCURACY_WORKFLOW.md).

A human can confirm the existing field, explicitly keep an unknown/incomplete
field, or accept/reject a pending proposal. Acceptance checks the original record
revision, validates the changed annotation, writes revision/audit history, and
leaves record status **draft**. It never marks a record verified. Old or concurrent
proposals must be reviewed again. Unknown fields stay in the unresolved count even
after choosing Keep unknown. Record-level verification remains a separate manual
decision in the original editor.

Evidence, field decisions and proposal statuses persist in separate SQLite tables.
They are exported in match JSON and in `review_metadata.json`; annotation CSVs
contain only current labels. Downloads and CLI exports validate IDs, duplicate
rows/events, finite timestamps, possession links, and scoring inconsistencies.
Errors block annotation export; warnings (including missing-shot candidates)
remain visible for review. Unknown labels and blank points are valid unresolved
data, never replaced with zero. A validation report can always be downloaded.
Scoreboard OCR is not enabled; unreadable clocks remain blank and clock labels can
be proposed through the same evidence-backed review form.
By - Ganaa

```bash
python -m basket3x3.cli review-import MGL_VS_US_WOMAN_2025_QUARTERFINAL \
  --possessions outputs/video_review/possessions.csv \
  --shots outputs/video_review/shots.csv
python -m basket3x3.cli review-queue MGL_VS_US_WOMAN_2025_QUARTERFINAL
python -m basket3x3.cli validate MGL_VS_US_WOMAN_2025_QUARTERFINAL
python -m unittest discover -s tests -v
```

## Temporal annotation accuracy workflow

Tactics (`primary_action`), shot mechanics (`shot_type`), dribble moves
(`dribble_move`), possession endings and shot results are now independent.
`action_sequence` preserves earlier screens and resets. Existing IDs, legacy
`action` values and original CSVs remain intact; the migration is additive.

The dashboard includes a configurable Gemini visual adapter, an explicit one-call
pilot, initial event proposals, previous/next unresolved navigation, field-level
Accept / Edit / Reject / Keep unknown, separate AI evidence, audited model
disagreements, and human reference sets with held-out evaluation. No labels are
verified automatically. API credentials, model access and quota must be configured
locally before inference is available.

Read [ACCURACY_WORKFLOW.md](docs/ACCURACY_WORKFLOW.md) for launch instructions,
Linux/Windows backend configuration, schema compatibility, operational definitions,
evaluation rules, limitations and verification commands.
