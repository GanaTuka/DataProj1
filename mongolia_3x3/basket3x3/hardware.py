"""Read-only local inference capability checks."""
import shutil
import subprocess
from pathlib import Path


def preflight():
    try:
        import torch
        device='CUDA' if torch.cuda.is_available() else 'CPU'
        version=str(torch.__version__)
        cuda_build=torch.version.cuda
    except (ImportError,OSError):
        device='Unavailable · install tracking dependencies'
        version=cuda_build=None
    gpu=None
    if shutil.which('nvidia-smi'):
        result=subprocess.run(['nvidia-smi','--query-gpu=name,driver_version,memory.total,memory.free',
                               '--format=csv,noheader'],capture_output=True,text=True,timeout=8)
        gpu=result.stdout.strip() if result.returncode==0 else None
    return dict(detector_device=device,torch_version=version,torch_cuda_build=cuda_build,
                nvidia_device=gpu,tesseract=shutil.which('tesseract'),ffmpeg=shutil.which('ffmpeg'),
                detector_weights=Path('yolo11n.pt').is_file(),external_api_cost=0)
