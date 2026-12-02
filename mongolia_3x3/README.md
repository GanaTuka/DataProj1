# Mongolia 3×3 autonomous video analytics

Register an original broadcast, open **Analyze**, and select **Run Full Analysis**. Results separate model candidates, unresolved evidence and automatically accepted fields. Registration, roster and kit metadata are the only V2 inputs admitted to a new generation.

```bash
cd /home/ganaa/Downloads/mongolia_3x3_starter/mongolia_3x3
source .venv/bin/activate
python -m pip install -e '.[app,tracking]'
# Ubuntu system dependencies
sudo apt install ffmpeg tesseract-ocr tesseract-ocr-eng
# With a local Ollama installation and server running
ollama pull qwen3-vl:2b-instruct
export BASKET3X3_MODEL=qwen3-vl:2b-instruct
streamlit run app.py --server.address 127.0.0.1
```

The detector requires a local yolo11n.pt. The migration has already run on the pilot workstation. For another V2 checkout, run `python -m basket3x3.migrate` before launch. For an unseen match, register its original video directly in Matches.

```bash
basket3x3 run MGL_VS_POL_WOMEN_2025_SEMIFINAL --model qwen3-vl:2b-instruct --interval 600 616
basket3x3 run MGL_VS_POL_WOMEN_2025_SEMIFINAL --model qwen3-vl:2b-instruct
basket3x3 status GENERATION
basket3x3 pause GENERATION
basket3x3 resume GENERATION
basket3x3 export GENERATION fresh-generation.json
python -m unittest discover -s tests
```

[Architecture](docs/ARCHITECTURE_V2_1.md) · [Migration](docs/DATA_MIGRATION_REPORT.md) · [Experiments](docs/REAL_VIDEO_EXPERIMENTS.md) · [Limitations](docs/KNOWN_LIMITATIONS.md)
