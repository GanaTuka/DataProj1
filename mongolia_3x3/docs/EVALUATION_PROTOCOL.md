# Evidence and evaluation protocol

1. Assign whole matches to tuning and evaluation before selecting passages. Include both sexes, jersey colors, different broadcasts, camera cuts and empty detections as more matches become available. Stratify by score changes and intervals without a score change.
2. In Dataset → Independent passage annotation, choose disjoint half-open intervals, freeze predictions, and ask the annotator to watch the original passage without looking at the model output. Record every visible release, original time, outcome and team. Explicitly submit empty passages. A second annotator can submit the same interval under a different identifier. Submissions are append-only. Separate source versions when footage changes.
3. An adjudicator resolves boundary cases and assigns prediction IDs to references after blind labeling. The first ID is the representative detection. Additional IDs for the same attempt count as duplicates and false positives. A prediction ID cannot be reused in one passage. Unmatched predictions are false positives; unmatched references are false negatives. Score each frozen method separately on the same passages and team scope. Never substitute corrected canonical rows for an earlier provider snapshot.
4. Run the evaluator on adjudicated JSON. Its input is an array of objects with match_id, interval, predictions and reference_attempts. Each prediction has id, video_s, team and result. Each reference has video_s, team, result and matches (an array of IDs, possibly empty). Split blocked attempts explicitly. Define whether blocked attempts qualify as shots before evaluating.
5. Report counts alongside precision, recall, F1, duplicates, known outcomes, wrong-team assignments and mean absolute release-time error. Classification reports use reference_examples, frozen predictions and confusion matrices. Retain reviewer disagreement. Tracking IDF1 and HOTA require independent track/box ground truth. No such labelled benchmark was identified.

```bash
basket3x3 evaluate-passages adjudicated-passages.json
basket3x3 evaluate --split held_out
```

## Pilot interpretation

Existing tuning artifact outputs/poland_passage_check.json includes three passages, two reported reference attempts and three predictions. One was a duplicate, zero predictions had a known outcome, and zero scores could be compared. One empty passage used assistant inspection. This is a selected tuning example. The database has zero held-out field examples with predictions. No whole-match precision, recall, shot completeness or causal tactical effects can be estimated from these observations.

The four comparison methods are historical Gemini, offline Film Review, local evidence alone and a hybrid review. Freeze outputs independently. Log elapsed time, hardware, input FPS, output resolution, provider usage and annotator time. No independent manual timing baseline or validated FPS ablation exists yet.
