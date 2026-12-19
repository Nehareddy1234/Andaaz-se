"""ffmpeg helpers: pull audio for Transcribe, grab frames for the vision model."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path


def ffmpeg_exe() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    import imageio_ffmpeg  # bundled static binary (used in Lambda)
    return imageio_ffmpeg.get_ffmpeg_exe()


def _run(args: list[str]) -> None:
    proc = subprocess.run(args, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {proc.stderr[-800:]}")


def extract_audio(video: str | Path, out_path: str | Path) -> Path:
    """Mono 16 kHz FLAC: small, and works for any input (.mov from iPhones included)."""
    out_path = Path(out_path)
    _run([ffmpeg_exe(), "-y", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000",
          "-c:a", "flac", str(out_path)])
    return out_path


def video_duration(video: str | Path) -> float:
    """Duration in seconds, read from ffmpeg's stderr (no ffprobe needed)."""
    proc = subprocess.run([ffmpeg_exe(), "-i", str(video)], capture_output=True, text=True)
    for line in proc.stderr.splitlines():
        line = line.strip()
        if line.startswith("Duration:"):
            h, m, s = line.split(",")[0].split("Duration:")[1].strip().split(":")
            return int(h) * 3600 + int(m) * 60 + float(s)
    return 0.0


def extract_frame(video: str | Path, seconds: float, out_path: str | Path, width: int = 768) -> Path:
    out_path = Path(out_path)
    _run([ffmpeg_exe(), "-y", "-ss", f"{max(seconds, 0):.2f}", "-i", str(video),
          "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "4", str(out_path)])
    if not out_path.exists() or out_path.stat().st_size == 0:
        raise RuntimeError(f"No frame at {seconds:.1f}s (past the end of the video?)")
    return out_path


def extract_frames_around(video: str | Path, seconds: float, out_dir: str | Path,
                          offsets=(-1.5, 0.0, 1.5), duration: float | None = None) -> list[Path]:
    """A few frames around a moment, so the model sees the gesture, not a single blurred instant."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    frames = []
    for off in offsets:
        t = seconds + off
        if t < 0 or (duration and t > duration - 0.1):
            continue
        try:
            frames.append(extract_frame(video, t, out_dir / f"frame_{t:08.2f}.jpg"))
        except RuntimeError:
            pass
    return frames
