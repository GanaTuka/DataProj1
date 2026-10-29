"""Optional person tracking on ONE continuous camera segment at a time.

Track IDs are not athlete identities. No ball/shot/tactic inference is performed.
"""
import csv
import json
import time
import uuid
from pathlib import Path
from .video import inspect_video


def track(path, out, start=0, seconds=30, model_name="yolo11n.pt", device="auto", imgsz=640):
    import cv2
    import torch
    import ultralytics
    from ultralytics import YOLO
    meta = inspect_video(path)
    if start < 0 or start >= meta["duration_s"] or seconds <= 0:
        raise ValueError("Choose a valid start and positive duration")
    if device == "auto":
        device = "0" if torch.cuda.is_available() else "cpu"
    if device != "cpu" and not torch.cuda.is_available():
        raise ValueError("CUDA unavailable. Install CUDA-enabled PyTorch or use --device cpu")
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    run = out / ("run_" + uuid.uuid4().hex[:10])
    run.mkdir()
    detector = YOLO(model_name)
    cap = cv2.VideoCapture(meta["path"])
    first = int(start * meta["fps"])
    last = min(meta["frames"], int((start+seconds)*meta["fps"]))
    cap.set(cv2.CAP_PROP_POS_FRAMES, first)
    fields = ["segment_id", "frame", "video_s", "track_id", "confidence", "x1", "y1", "x2", "y2"]
    begin = time.perf_counter()
    processed = 0
    run_info = dict(video=meta, first_frame=first, end_frame_exclusive=last,
                    model=model_name, device=device, imgsz=imgsz,
                    ultralytics=ultralytics.__version__, torch=torch.__version__,
                    note="Person candidates only; identity and court membership unverified")
    status = "failed"
    try:
        with (run / "tracks.csv").open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            for idx in range(first, last):
                ok, frame = cap.read()
                if not ok:
                    raise ValueError(f"Decode stopped at frame {idx}; partial output retained")
                result = detector.track(frame, persist=True, tracker="bytetrack.yaml", classes=[0],
                                        device=device, imgsz=imgsz, conf=0.25, verbose=False)[0]
                boxes = result.boxes
                if boxes is not None and boxes.id is not None:
                    for box, ident, conf in zip(boxes.xyxy.cpu().tolist(), boxes.id.cpu().tolist(), boxes.conf.cpu().tolist()):
                        writer.writerow(dict(segment_id=run.name, frame=idx, video_s=idx/meta["fps"],
                                             track_id=int(ident), confidence=conf, **dict(zip(fields[-4:], box))))
                if processed == 0:
                    cv2.imwrite(str(run / "preview.jpg"), result.plot())
                processed += 1
        status = "complete"
    finally:
        cap.release()
        elapsed = time.perf_counter() - begin
        run_info.update(status=status, processed_frames=processed, elapsed_s=elapsed,
                        processing_fps=processed/elapsed if elapsed else 0)
        (run / "run.json").write_text(json.dumps(run_info, indent=2))
    return str(run)
