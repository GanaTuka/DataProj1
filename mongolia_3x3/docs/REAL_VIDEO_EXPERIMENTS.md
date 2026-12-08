# Real-video experiments, 2 December 2026

All runs used decoded frames of the registered originals. No cloud API was invoked. The Poland semifinal source is 1920 × 1080 AV1, nominally 50 FPS, duration 1801.72 s, time base 1/12800, SHA-256 fc10a099486b5b842ebcff9109ca6d19cafd05d1360be38dc3079430799575f1. The fixed 600 s passage start was selected independently of the historical scoring timeline.

| Experiment | Generation | Evidence |
|---|---|---|
| Poland full local CV | eb094c9e0ccc41fd8e808997396b767a | 31 scene checkpoints spanning the original, 132 continuous camera intervals processed for person and sports-ball candidates. OCR checkpoints are separate. |
| Poland 600–616 s, Moondream | ba56abfbaa804e9ca817a58d119b3e0e | 2 primary, 2 blind reviewer and 2 targeted calls. Three invalid passes, zero primary candidates, zero accepted. |
| USA unseen passage, Moondream | 739de9dc95c645be9c6232e4659746d6 | 3 primary, 3 blind reviewer and 3 targeted calls. Three invalid passes, zero primary candidates, zero accepted. No scoreboard layout registered. |
| Poland 600–616 s, Qwen3-VL 2B | fed20cca69c84b4f8e2b345c33014078 | Cold model request timed out. After resume, both initial passes exhausted the 500-token budget with empty structured content. Original failure and subsequent results retained. |
| Poland 600–616 s, Qwen3-VL 2B, explicit thinking control | b8a46565710542909253f00265e002fb | Both first-window responses again returned empty content with length termination. Use the generation status command for subsequent requests. |

Local detector benchmark on 600–602 s processed 99 frames on CPU in 9.76 s, including 1.15 s decode and 4.54 s detector inference. At 640 and 960 input sizes the generic detector emitted a sports-ball candidate in four of eight sampled frames at each size. There are no independent ball labels for those frames. Ollama placed the vision models on the RTX 3050. PyTorch reported a CPU-only build. The two timings therefore measure different tasks.

The prediction store tracks requests, original frame indices, decoded presentation timestamps, raw content, returned model, digest and generated token counts. To obtain current measured stage coverage, cumulative elapsed seconds and candidate/acceptance counts, run the command below using a generation ID from the table.

```bash
.venv/bin/python -m basket3x3.cli status GENERATION
```

Score reconciliation, missed-shot recall, tactical classification performance, model-review improvement, track identity accuracy and ball detection recall remain unmeasured. An empty event list or an invalid response provides no evidence that a passage contained no shots. The full local CV run and the short model experiments have different denominators. Runtime and software tests cannot establish basketball accuracy.

**Completed full-match local stages.** All three covered 1801.72 source seconds. Scene detection used 469.58 cumulative stage seconds, the detector used 261.08 s and OCR used 572.27 s. There were 4585 object observations across 132 camera intervals. Of 901 samples, OCR read the selected-team score in 717, opponent score in 745 and game clock in 434. The last stable scores were 18 and 17. No previous score was supplied as a target. Shot-clock coverage was unavailable. The active database passed SQLite integrity_check after processing.

The explicit Qwen3-VL 2B Instruct variant (registry digest prefix afc393e3572c) returned structured event JSON on Poland images. Its first pilot observation omitted the required observable description and remained invalid. Protocol 4 instructs the model to describe each event and requires a nonempty note in the response schema. Full-match generation 775461737e3f49bd830fc92468965c6f launched on the original Poland video with that protocol, reusing the independently computed local scene, object and OCR checkpoints. The full model result was pending at the time of this report. Inspect that generation for current primary, reviewer and targeted coverage. Resume the same ID after an interruption. The application also displays local model token counts; external API cost for these experiments was zero.

### Team overlay check, 8 December

The cached overlay uses local YOLO11n at input size 1280 on the existing tracking timestamps. It tests the registered jersey colour, floor near the feet and wide-court image cues. The original person tracks remain available separately. Twelve frames nearest to 75, 225, …, 1725 original seconds were visually inspected. At 74.5 s, 225.6 s and 1125.0 s all three blue on-court players were boxed. At 525.7 s the player partly hidden behind the score graphic was missed. At 1574.4 s a close-up initially produced a spectator box; the court-view check suppressed it. This same sample informed the change and is unsuitable as an independent accuracy benchmark. A rerun of the check produced the local contact sheet `outputs/autonomous/poland-team-frame-check.jpg`.
