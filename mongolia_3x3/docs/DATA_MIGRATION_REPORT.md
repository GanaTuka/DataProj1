# Pilot migration

Clean checkout baseline f6581e07. SQLite online backup passed integrity_check. Snapshot SHA-256 7185f8581ec09113dac82746f3ca3ca2039fa7fb5048dc3f2574982347177718. The matching .impact.json under data/quarantine lists per-record revision counts, changed fields, lineage flags and disposition. A field that changed does not establish independent provenance.

| Archived population | Count |
|---|---:|
| Match registrations | 2 |
| Historical event rows | 245 |
| Revision entries | 323 |
| Suggestions | 678 |
| Analysis audits | 367 |
| Reference example entries | 4 |
| Request reservations / match jobs | 133 / 2 |
| Camera checkpoints | 31 |

Ten rows showed both AI lineage and human edits. All 245 rows were quarantined, including ambiguous rows. The original project.sqlite remains separate. The fresh active database imported only registration fields, with zero prior candidates, shots, suggestions, labels or scoring observations. Nine old output roots were moved under data/quarantine/v2_artifacts. restore_paths.json maps each original path to its archived location. The offline reference file preserves historical reference entries without granting them evaluation eligibility.

Rollback uses a separate checkout of f6581e07 and a copy of the verified snapshot. Restore artifact paths using the mapping. Preserve the autonomous database independently.
