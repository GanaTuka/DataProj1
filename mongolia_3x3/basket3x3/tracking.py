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
    from bisect import bisect_left
    from fractions import Fraction
    import subprocess
    from .frame_manifest import probe
    stream=probe(path)
    decoded=subprocess.run(['ffprobe','-v','error','-select_streams','v:0','-read_intervals',f'%+{start+seconds+2}','-show_frames','-show_entries',
        'frame=best_effort_timestamp','-of','json',str(path)],capture_output=True,text=True,check=True)
    ticks=[int(f['best_effort_timestamp']) for f in json.loads(decoded.stdout)['frames']]
    base=Fraction(stream['time_base'])
    times=[float((pts-stream.get('start_pts',0))*base) for pts in ticks]
    first=bisect_left(times,start)
    last=bisect_left(times,start+seconds)
    cap.set(cv2.CAP_PROP_POS_FRAMES, first)
    fields = ["run_id","segment_id","pts", "frame", "video_s", "track_id", "confidence", "x1", "y1", "x2", "y2"]
    begin = time.perf_counter()
    processed = 0
    run_info = dict(video=meta, source_interval=[start,min(start+seconds,meta["duration_s"])], first_frame=first, end_frame_exclusive=last,
                    stream=stream,model=model_name, device=device, imgsz=imgsz,
                    ultralytics=ultralytics.__version__, torch=torch.__version__,
                    note="Person candidates only; identity and court membership unverified")
    status = "failed"
    preview = None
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
                        writer.writerow(dict(run_id=run.name,segment_id="segment_1",pts=ticks[idx], frame=idx, video_s=times[idx],
                                             track_id=int(ident), confidence=conf, **dict(zip(fields[-4:], box))))
                annotated = result.plot()
                if preview is None:
                    preview = cv2.VideoWriter(str(run / "preview.mp4"), cv2.VideoWriter_fourcc(*"mp4v"),
                                              meta["fps"], (frame.shape[1], frame.shape[0]))
                    if not preview.isOpened():
                        raise ValueError("Could not write tracking preview")
                preview.write(annotated)
                if processed == 0:
                    cv2.imwrite(str(run / "preview.jpg"), annotated)
                processed += 1
        if not processed:
            raise ValueError("No decoded frames in this interval")
        preview.release()
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(run / "preview.mp4"), "-an", "-vf", "scale=960:-2",
                        "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                        str(run / "tracking.mp4")], check=True)
        (run / "preview.mp4").unlink()
        status = "complete"
    finally:
        if preview is not None:
            preview.release()
        cap.release()
        elapsed = time.perf_counter() - begin
        run_info.update(status=status, processed_frames=processed, elapsed_s=elapsed,
                        processing_fps=processed/elapsed if elapsed else 0)
        (run / "run.json").write_text(json.dumps(run_info, indent=2))
    return str(run)
