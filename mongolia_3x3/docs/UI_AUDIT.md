# Match workspace audit and implementation plan

Historical V2 document. For the current runtime see [V2.1 architecture](ARCHITECTURE_V2_1.md).

The frontend is a single Streamlit entry point with three eager tabs. It uses native widgets, pandas tables and Streamlit bar charts. There is no separate routing or CSS framework. SQLite stores registered games, revisioned possession and shot payloads, and clip checkpoints. The manual Gemini submission path builds bounded MP4s and stores drafts. Editors, summary functions and validated CSV/JSON downloads already work.

| Observed issue | Implementation stage |
|---|---|
| Generic title and registration form precede every match. Processing and editing compete for attention. | 1. Add a match header, consistent dark theme, overview and task-specific tabs. |
| Long forms use opaque IDs. Raw tables expose paths and technical metadata. A transient play button loses footage on reruns. | 2. Give editors a chronological, timestamped event selector, persistent clip control and text status. Keep IDs for saving and exporting. |
| Run progress and request previews appear as dictionaries. Error and loading states exist but sit among configuration details. | 3. Surface completed clips, gaps and request counts; retain audits behind disclosures. |
| Draft counts and verified accuracy lack a concise overview. The grouped shooting chart can visually stack makes on top of attempts. | 4. Present verified makes/attempts together, separate event inventory and show makes vs misses. Retain tactical denominators and all download gates. |

The active product supports match registration, local playback, manual edits, AI draft generation, resume/retry, grouped shooting and tactic summaries. Legacy second-pass and accuracy-evaluation panels exist outside the normal workspace. Optional tracking is a separate CLI feature. Player breakdowns depend on roster labels; historical player identity, coordinate heatmaps, cross-game comparisons and coaching recommendations are future capabilities.

Use native responsive controls, text alongside state colors, and scrollable tables. Validate with the existing SDK mocks and Streamlit interaction tests, a separate smoke check of report and review states, and a launch/build check. Keep data contracts and algorithms intact.
