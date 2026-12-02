# Local visual provider

Ollama receives a numbered contact sheet assembled from original frames in chronological order. Each response is retained with original sample times and indices, model identifier, token counts when supplied, raw generated text and processing role. The model manifest digest is pinned within a run. Generation timeout is 300 seconds after a 120-second Qwen pilot timed out during cold vision inference; a transport failure stops the worker with committed checkpoints intact.

Moondream (1.7 GB) and Qwen3-VL 2B (1.9 GB) are local vision models. The adapters use image input. Model readiness requires a locally installed tag with vision capability. No API key or paid cloud request is involved. [Ollama vision API](https://docs.ollama.com/capabilities/vision) · [Moondream](https://ollama.com/library/moondream) · [Qwen3-VL](https://ollama.com/library/qwen3-vl:2b)

On the pilot workstation nvidia-smi saw driver 580.178.04 and a 6144 MiB RTX 3050. Ollama loaded Moondream on CUDA. PyTorch 2.15.0+cpu reports no CUDA build, so the YOLO branch ran on CPU. To enable YOLO CUDA, install matching torch and torchvision CUDA wheels in a separate virtual environment and verify torch.cuda.is_available() before changing the application interpreter. [PyTorch installation selector](https://pytorch.org/get-started/locally/)

The default uses the explicit 2B Instruct tag. The shorter 2B tag in the initial experiments resolved to the thinking variant, which repeatedly exhausted its output budget. [Official model tags](https://ollama.com/library/qwen3-vl/tags)
