"""Synthetic test media. No copyrighted footage or music is ever used in this repo.

The key fixture is an 'indexed' clip: frame i is a flat grey of value (i * STEP) % 256, encoded
losslessly (FFV1). After any cut or speed change, reading a frame's mean grey tells you exactly
which source frame it came from, so frame-accuracy becomes a hard assertion instead of eyeballing.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

STEP = 7  # coprime with 256, so 256 consecutive frames all get distinct values
W, H = 64, 36


def ff(*args: str) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


def indexed_clip(path: Path, frames: int, fps: str = "24000/1001", replacement: dict[int, int] | None = None) -> Path:
    """Lossless clip where frame i has grey level (i*STEP) % 256."""
    proc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}",
                             "-r", fps, "-i", "-", "-c:v", "ffv1", "-pix_fmt", "gray", str(path)], stdin=subprocess.PIPE)
    for i in range(frames):
        index = (replacement or {}).get(i, i)
        proc.stdin.write(np.full((H, W), (index * STEP) % 256, np.uint8).tobytes())
    proc.stdin.close()
    assert proc.wait() == 0
    return path


def source_index(value: float) -> int:
    """Invert the grey level back to a source frame index (valid for clips < 256 frames)."""
    v = int(round(value))
    return next(i for i in range(256) if (i * STEP) % 256 == v)


def frame_means(path: Path) -> list[float]:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True, check=True).stdout
    return [float(f.mean()) for f in np.frombuffer(raw, np.uint8).reshape(-1, H, W)]


def tagged_h264(path: Path, seconds: float = 2, fps: str = "24", tags: bool = True, audio_db: float | None = -20) -> Path:
    """testsrc2 H.264 with optional BT.709 tags and a sine tone at a known level."""
    args = ["-f", "lavfi", "-i", f"testsrc2=size=320x180:rate={fps}:duration={seconds}"]
    if audio_db is not None:
        args += ["-f", "lavfi", "-i", f"sine=frequency=1000:sample_rate=48000:duration={seconds}",
                 "-af", f"volume={audio_db + 20 * np.log10(8)}dB", "-c:a", "pcm_s16le"]
    args += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18"]
    if tags:
        args += ["-vf", "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709",
                 "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709", "-movflags", "+write_colr"]
    ff(*args, str(path))
    return path


def vfr_clip(path: Path) -> Path:
    """Variable frame rate: drop every third frame but keep the original timestamps."""
    ff("-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24:duration=2", "-vf", "select='not(eq(mod(n\\,3)\\,2))'",
       "-fps_mode", "vfr", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path))
    return path


def noise_wav(path: Path, seconds: float = 4, delay_ms: float = 0, seed: int = 1) -> Path:
    """Deterministic white noise (seeded), optionally delayed: ideal for cross-correlation tests."""
    rate = 48000
    x = np.random.default_rng(seed).uniform(-0.5, 0.5, int(rate * seconds)).astype(np.float32)
    pad = np.zeros(int(rate * delay_ms / 1000), np.float32)
    data = np.concatenate([pad, x])
    proc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(rate), "-ac", "1", "-i", "-",
                             "-c:a", "pcm_s16le", str(path)], stdin=subprocess.PIPE)
    proc.stdin.write(data.tobytes()); proc.stdin.close()
    assert proc.wait() == 0
    return path
