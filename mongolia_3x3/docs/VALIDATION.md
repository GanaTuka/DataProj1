# Validation — 2026-10-24

Historical V2 document. For the current runtime see [V2.1 architecture](ARCHITECTURE_V2_1.md).

Passed: 16 unittest checks (14 data/metric integrity checks and 2 integration checks).
The integration checks cover Streamlit demo rendering, possession/shot edits and
persistence, plus synthetic video metadata and frame extraction.
Separate CLI smoke check passed: demo creation, report, JSON and CSV export.

Test host: Python 3.12.14
- streamlit: 1.66.1
- pandas: 2.2.3
- opencv-python-headless: 4.14.0.94

The test host uses headless OpenCV. Desktop setup uses opencv-python.
GPU/CUDA execution, pretrained weight downloads, person tracking on real footage,
and runtime performance on the user's RTX 3050 have NOT been validated here.
No real women's national-team video or labels were supplied or analyzed.
The included demo is invented and cannot support basketball conclusions.
Dependency ranges allow compatible updates; capture your local environment after setup.

Run: python -m unittest discover -s tests -v
