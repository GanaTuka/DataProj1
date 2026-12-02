# Autonomous V2.1

```mermaid
flowchart LR
 V[Original video] --> S[Camera transitions]
 S --> D[Detector and segment-local ByteTrack]
 V --> O[Scoreboard readings]
 S --> P[Timestamped visual observations]
 S --> B[Blind second visual pass]
 P --> X[Candidate matching]
 B --> X
 X --> T[Bounded targeted video observations]
 T --> R[Field-level reconciliation]
 D --> R
 O --> R
 R --> A[Accepted fields and unresolved results]
```

generation.py owns the clean SQLite boundary. autonomous.py coordinates resumable stages. vision_provider.py submits only local image packets. verification.py compares evidence; offline_events.py reconstructs provisional possessions from control transitions. The app reads one generation at a time. No manual confirmation is required. Object proposals and independent research references have separate storage. A field accepted by a model policy has no human-verification designation.
