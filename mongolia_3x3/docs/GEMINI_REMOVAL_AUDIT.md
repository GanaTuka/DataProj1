# Runtime removal

The previous provider adapter, response schema, initial/correction pilots, match request scheduler, historical-draft editors, dependency extra and provider-specific environment template were retired. The active entry point and CLI open only the autonomous SQLite application ID. The migration tool alone reads the old schema and inspects lineage markers. No model accesses an archive, a historical score, a correction, or a previous event ID.

The previous generation is recoverable from commit f6581e07, the archived SQLite snapshot and the original media. Existing user credentials in ignored local files are not loaded. Installing V2.1 does not require the retired SDK. The active-import regression test scans the application and package, and migration tests exercise an edited provider-origin row.
