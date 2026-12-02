# V2 architecture and migration audit

Historical V2 document. For the current runtime see [V2.1 architecture](ARCHITECTURE_V2_1.md).

## Pilot baseline

The local working tree and remote HEAD both pointed to c1244ca before this change. The live SQLite database held two registered original videos, 245 canonical records, 323 revision entries, 678 suggestions, 260 analysis audit entries, two match jobs and four reference-example entries. The pre-change suite passed 118 tests. The backup uses SQLite's online backup API and passed an integrity check.

| Poland population before V2 | Count | Definition |
|---|---:|---|
| Completed Gemini request windows | 120/120 | One completed job. A separate earlier job failed. |
| Drafts added by that job | 44 possessions, 31 shots | Sum across original, boundary and shorter-retry tasks. Initial task counters alone give 43 and 30. |
| Current canonical rows | 97 possessions, 71 shots | Includes two excluded possessions and nine excluded shots. Other provenance and later revisions contribute. |
| Eligible plays | 88 | Eligibility also removes replay, duplicate and waved-off rows. |
| Reviewed tracking intervals | 14 | Eligible plays with a saved camera window inside possession bounds. |
| Offline scoring observations | 14 | Linked attempts sum to 18 Mongolia points. Final score on file is 18–17. |

## Responsibility and evidence

| Boundary | Existing behavior and decision |
|---|---|
| Ingestion and storage | SQLite owns event IDs, edits and history. Keep Store and the original media paths. Fingerprint new registrations and retain FFprobe stream metadata. |
| Remote observation | The Gemini adapter, response schema and provider interface in inference.py are implemented. match_analysis schedules overlapping inputs and preserves checkpoints. drafts validates and deduplicates returned records. A returned label can still be factually wrong. Keep these as optional providers. |
| Local observation | scenes scans original footage including zero-event passages. scoreboard reads explicit overlay regions. These stages produce inspectable observations independently of a provider. |
| Film evidence | The old Film Review selected the latest offline review and joined child audits. This was a reader for previous observations. Move its evidence joins outside Streamlit; keep the timeline, links and comments. No callable Codex film-review model was found. |
| Event reconciliation | Use existing possession/attempt IDs and independent outcome and release fields. Reconcile score transitions with explicit film links. Show conflicting saved attempt observations together. Ambiguous score transitions stay unlinked. |
| Review and rules | plays computes awarded and play points. review checks links, scores, replay candidates and dates. result_review recovers attributable suggestions. Human decisions still use revision-checked writes. |
| Tracking | YOLO detects people, ByteTrack assigns segment-local IDs, connections renders in image coordinates. Cached segment jobs and match-specific kit suggestions reduce manual work. |
| Research | Analytics reads qualified events. Frozen continuous passages include empty detections; independently labelled references and tracking boxes are separate artifacts. |

Overlapping provider windows can contain competing releases, incomplete possession lead-up and missing outcomes. The saved passage check contains two candidate IDs for one layup. Legacy reused-event logs sometimes record only the destination, limiting reconstruction. These facts explain failure modes. They cannot establish a single cause for every wrong-team, tactical or outcome label. Historical provider results are retained verbatim.

```mermaid
flowchart TD
 V[Original video] --> C[Camera evidence]
 V --> O[Scoreboard readings]
 C --> T[Segment scoped person tracks]
 F[Imported film observations] --> L[Evidence joins]
 O --> L
 G[Optional Gemini observations] --> L
 E[Canonical possessions and attempts] --> L
 L --> R[Review and revision history]
 T --> R
 R --> E
 E --> A[Qualified analytics and datasets]
```

## Delivery boundary

The implemented increment covers storage compatibility, local camera processing, bounded scoreboard reading, tracking proposals, passage references and the match workspace. Advanced ball-based possession detection, semantic replay classification, calibrated court metrics, learned tactics and automatic verification remain research work. Reorganizing every module into a new package would break existing imports while adding little separation. The local processing modules have no Streamlit dependency.

## Rollback

Older code reads the same event and history tables. The camera table is additive. New audit workflows carry explicit workflow names. To roll back the application, use the previous code with the current database. Restoring an earlier database would also revert later human edits. Preserve a fresh backup first and inspect the archived copy separately.

## Real-video integration measurements

The Poland scan covered 1,801.72 seconds in 31 committed windows, producing 3,604 sampled readouts, 131 candidate transitions and 132 camera segments. Decode windows took 339.98 seconds in total. Resuming scanned zero windows. The neutral-court stage examined 105 segments of at least two seconds in 73.03 seconds, proposed 62 court views and left 43 unknown. Semantic accuracy and missed cuts were not measured.

A local Tesseract passage test used eight original frames at 90–97 s. The first overlay crop repeatedly read the opponent score as 7. Narrower digit boxes returned 1 on all eight samples; the Mongolia plateau yielded a candidate at 94 s, supported at 95 s. The offline review recorded the update at 93.25 s. The revised pass took 6.48 s. This is tuning on the same passage. Both experiments are retained in the audit.

The CPU YOLO11n probe at image size 640 and confidence threshold 0.25 returned 8–11 people per sampled frame and zero sports-ball detections across eight frames at 16–17.75 s. It took 2.90 seconds including seeks. The generic weights have no dedicated rim class. A real YOLO/ByteTrack batch interval at 284–286 s took 98.73 seconds end to end. A second invocation reused the output in 0.52 seconds. This environment's PyTorch reported CUDA unavailable. GPU throughput and memory remain unmeasured. Current tracking probes timestamps from the beginning of the stream; late intervals can be expensive.
