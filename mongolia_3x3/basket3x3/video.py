"""Local video utilities. OpenCV is imported only when needed."""
import math
from pathlib import Path


def inspect_video(path):
    import cv2
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise ValueError(f"Video not found: {path}")
    cap = cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened():
            raise ValueError("Cannot open video; try an H.264 MP4")
        fps = cap.get(cv2.CAP_PROP_FPS)
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if not math.isfinite(fps) or fps <= 0 or frames <= 0:
            raise ValueError("Cannot determine video duration/fps")
        return dict(path=str(path), fps=fps, frames=frames, duration_s=frames/fps,
                    width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
                    height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
    finally:
        cap.release()


def frame_at(path, seconds):
    import cv2
    cap = cv2.VideoCapture(str(path))
    try:
        cap.set(cv2.CAP_PROP_POS_MSEC, seconds*1000)
        ok, frame = cap.read()
        if not ok:
            raise ValueError("Cannot decode this frame")
        return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    finally:
        cap.release()
