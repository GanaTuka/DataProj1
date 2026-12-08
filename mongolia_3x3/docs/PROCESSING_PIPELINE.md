# Running and resuming

Run Full Analysis starts a local worker. A generation freezes the original fingerprint, source stream, team metadata, model, retry budget and source interval. SQLite commits each completed unit atomically. The worker takes a generation lock. Pause and cancel are checked between units. A cancelled job remains available for export. Resume retries incomplete units; starting with --new preserves the earlier generation. A source fingerprint change blocks resume.

Scene decoding uses 60-second storage checkpoints and approximately 2 Hz inspection. Camera cuts divide tracking segments. Person and sports-ball detections are sampled sparsely for the full broadcast. OCR samples both registered score regions where configured. New VLM packets cover all camera views, including possible replays and regions without a score change. Each sampled interval has separate review and targeted evidence. Coverage in source seconds describes execution. It cannot measure possession recall.

Use Results to inspect source footage and decision evidence. Use Dataset to export a generation or detector proposals. Supply the same underlying match group for alternate broadcasts. The YOLO proposal list includes only frames with predicted boxes. An empty model output is unlabeled. Bounding boxes are pixel-space detector outputs; permanent athlete identities and physical coordinates require separate evidence.

### Selected-team overlay for a whole generation

From the application directory run `.venv/bin/python -m basket3x3.team_frames GENERATION` after object sampling. It reads the original video and registered jersey colour and runs the local person detector on every saved tracking sample. The batch checks source and weight fingerprints and decoded frame times, and checkpoints each sample under `outputs/autonomous/team-frames/`. Repeat the command to finish an interrupted batch. Analytics → spatial review reads this same cache. Empty cached frames mean no qualifying detections. Person tracks, verified basketball events and training labels remain separate. The grey-floor and jersey-colour cue is experimental for wide broadcast views; the overlay provides no player identity or reliable count under occlusion. Sampling typically covers about one frame every two seconds rather than native frame rate.

### Continuous attack clips

Analytics displays the reviewed intervals in `docs/film_examples/poland-attacks.json` for the matching source fingerprint. Generate their overlays with `.venv/bin/python -m basket3x3.attack_video GENERATION`. Each output uses decoded source frames at the source frame rate and resets ByteTrack at the start of the excerpt. The manifest holds selected film-review windows. Full possession coverage requires independently reviewed boundaries. Track boxes can be lost under occlusion or rejected by the jersey and floor filter. Pixel-space boxes from varying camera views cannot support a common court heatmap without validated calibration.
