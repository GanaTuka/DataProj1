# Basketball analysis workspace

UI UX Pro Max recommended a data-dense dashboard. Its local UX searches supported visible workflow stages, native keyboard controls, user-controlled video and a tabular alternative for charts. The generated enterprise landing pattern did not fit a match-review application. The product opens into a match library and keeps five analytical workspaces.

| Token | Value and use |
|---|---|
| Background and surfaces | #0C121B workspace, #182433 inputs and surfaces, #111B28 sidebar |
| Border | #39495B for panel and control boundaries |
| Text | #F0F5FA primary, #B3BECD neutral secondary and unresolved status |
| Controls | #67DFC8 primary action, bordered native secondary buttons |
| Status | #80E5BC complete, #8CD6FF running, #FFCF85 paused or partial, #FFA7B2 blocked or failed. Text labels accompany all states. |
| Typography | System sans for English and Mongolian, monospace for shortened generation IDs |
| Rhythm | Native Streamlit spacing, compact adjacent controls, large gap between video and evidence, 8 px control radius |

The Streamlit theme owns the surfaces, typography and native widget focus. Use columns where information benefits from simultaneous viewing. On narrow screens Streamlit collapses its navigation and stacks the video and evidence columns. Results provides a keyboard-operable event selector and sortable timeline. Shooting retains a selector alongside the interactive chart. Analytics groups the existing views into Match overview, Shooting, and Movement & coaching. The coaching and spatial measurements keep their original denominators and uncertainty.

Run from the project directory with the existing environment.

```bash
.venv/bin/python -m streamlit run app.py --server.address 127.0.0.1
```

For an isolated preview, create a consistent SQLite snapshot with the SQLite backup API and set `BASKET3X3_AUTONOMOUS_DB` to its path. Run the preview on another port. Source media and generated clip caches are still resolved by the recorded paths and the project working directory.
