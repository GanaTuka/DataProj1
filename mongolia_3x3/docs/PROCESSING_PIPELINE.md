# Local processing

Register a match and select the original file, team, opponent and roster. In Matches set jersey colors for this broadcast. Different matches may use different kits.

```mermaid
flowchart LR
 A[Original SHA-256 and stream] --> B[60 s decode checkpoints]
 B --> C[Sampled camera transition candidates]
 C --> D[Wide court view proposals]
 C --> E[Reviewed live intervals]
 E --> F[Cache one tracker run per interval]
 D --> F
 A --> G[Optional scoreboard passage]
 G --> H[Compare stable readings with film evidence]
```

1. In Analyze use **Run or resume local camera scan**. FFmpeg samples decoded presentation times at approximately 2 Hz, scales to 160 × 90 and runs scdet with threshold 12. It warms up across processing windows. Completed contiguous windows share camera segments unless a transition was detected. Failed windows are visible gaps. Source fingerprint, software version and configuration determine cache identity.
2. **Find wide court views** checks three frames per candidate segment at least two seconds long. A large neutral lower-court region and a diagonal line in two samples propose a court view. This cue can fire on replay or graphics. Known replay intervals suppress tracking candidates. Unreadable or unsupported views remain unknown.
3. **Track supported intervals** starts sequential person tracking on reviewed intervals intersected with camera segments. Opt in separately to candidate camera segments without established team control. The cache includes source, local weight hash, Ultralytics version, device and bounds. Relaunch to resume. Completed intervals reuse their files. A process leaving a partial directory cannot mark a new interval successful. Each new run starts a fresh tracker. Inspect run.json and tracks.csv under outputs/tracking.
4. **Scoreboard readings** accepts a bounded passage and normalized rectangles for team and opponent score, and optional clocks. Confirm region orientation on the original image. Tesseract samples once per second by default. Raw text, parsed value, PTS, layout and version are retained. Two equal successive readings support a plateau. Single-frame misreads, missing graphics and delayed updates remain possible. A change is a candidate; inspect preceding footage and the linked Film Review evidence. The Poland layout is a starting preset for that broadcast.
5. **Optional Gemini analysis** retains request preview, model, FPS, timeout, quotas, checkpoints and targeted outcome context. Local processing sends zero provider requests. Existing film, human and Gemini evidence remains distinguishable.
6. Use **Review** for linked shots, selected play video, unresolved values, raw evidence and revision-checked correction. Use **Dataset** to export JSON with audit records or validated CSVs.

The Streamlit process executes local jobs synchronously. Ending it stops work; committed windows and finished tracks survive. A changed configuration creates a new job. No background scheduler is required.

```bash
basket3x3 games
basket3x3 scan-scenes MGL_VS_POL_WOMEN_2025_SEMIFINAL --limit 1
basket3x3 scan-scenes MGL_VS_POL_WOMEN_2025_SEMIFINAL
basket3x3 validate MGL_VS_POL_WOMEN_2025_SEMIFINAL
basket3x3 export MGL_VS_POL_WOMEN_2025_SEMIFINAL --out outputs/poland-v2-export
```

A fresh export directory is required. Validation errors block canonical export. Validation findings and raw evidence can still be inspected.

## Optional court calibration experiment

Run `basket3x3 calibrate-frame landmarks.json` for a single original frame. Supply image_size as [width,height], decoded integer pts, segment identifier, fit (at least four distinct landmarks) and holdout (at least two separate landmarks). Each point is [x_px,y_px,x_m,y_m]. Use a consistent floor origin on the baseline and axes along the sidelines. The prototype uses the 15 × 11 m playing surface. Inspect the held-out residuals in meters and the landmark distribution. A moving camera needs renewed calibration. Live analytics continue to display pixel coordinates. [FIBA equipment appendix, playing floor](https://fiba3x3.com/docs/equipment-and-software-appendix-to-the-3x3-official-rules.pdf#page=14)
