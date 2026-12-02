# Next research milestones

Historical V2 document. For the current runtime see [V2.1 architecture](ARCHITECTURE_V2_1.md).

1. Blindly annotate disjoint continuous passages, including possessions without attempts. Obtain a second reviewer on a subset. Freeze each method's predictions and report denominators before tuning on errors.
2. Expand to independent matches and repeat the camera-cut and scoreboard calibration experiments. Label wide/close/replay transitions and track sudden pans. Evaluate court proposals against those annotations before using them to infer live coverage.
3. Improve missed-attempt and control-transition detection. The current small YOLO model found zero sports balls across eight sampled Poland frames at 16–17.75 s. Label ball, players, rim, officials and difficult negatives. Measure detection recall and track fragmentation before inferring ball ownership or image trajectories.
4. Extend structured possession reconstruction and tactical subtypes after passage labels establish reliable controls, releases, rebounds, resets and endings. Compare against a simple labelled baseline. Calibrate each camera segment with independent court landmarks and measure residuals before reporting meters.
5. Benchmark 2/4/8/16 Hz sampling on frozen passages, including CPU/GPU time and memory, without treating frame count as accuracy.

```mermaid
flowchart LR
 M[Group independent matches] --> S[Freeze split]
 S --> P[Sample events and difficult backgrounds]
 P --> B[Label object boxes and track identities]
 B --> Q[Independent label checks]
 Q --> T[Train on training matches]
 T --> E[Evaluate held-out matches]
```

In Dataset prepare the versioned tracking manifest, choose an attempt and extract original frames. Each sample has separate box annotation state. An empty box list from extraction means unlabeled. Mark reviewed empty frames explicitly. Preserve source dimensions, transform, time base, original frame index and PTS. Version 2 assigns a deterministic split from the source fingerprint so identical re-registrations stay together. Keep alternate edits of the same match in one manually assigned group before assembling a training corpus; a content hash cannot identify re-encodes. Keep older manifest versions out of newly assembled splits until reconciled.

A single-frame homography prototype is available through calibrate-frame. It has synthetic geometry coverage and has not been validated on manually measured Poland landmarks. Keep its output out of movement statistics until temporal stability and residuals are established.
