"""Measure audio offset between two files by cross-correlation.

Use it to prove a mix is aligned to the reference (offset 0), or to find how far a
re-exported track slipped. AAC encoders add ~1024 samples of priming delay (~21 ms at 48 kHz),
so a raw AAC file often measures a small positive lag even when the edit is correct.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np


def decode_mono(path: str | Path, rate: int = 8000, seconds: float | None = None) -> np.ndarray:
    """Decode the first audio stream to mono float32 PCM at `rate` Hz."""
    cmd = ["ffmpeg", "-v", "error", "-xerror", "-i", str(Path(path).resolve()), "-map", "a:0", "-ac", "1", "-ar", str(rate)]
    if seconds:
        cmd += ["-t", str(seconds)]
    cmd += ["-f", "f32le", "-"]
    result = subprocess.run(cmd, capture_output=True)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace").strip()[-500:])
    raw = result.stdout
    return np.frombuffer(raw, dtype="<f4")


def offset_seconds(reference: str | Path, other: str | Path, rate: int = 8000, seconds: float = 30.0) -> tuple[float, float]:
    """How many seconds `other` lags `reference` (positive = later), and the normalised peak (0-1).

    FFT-based full cross-correlation: O(n log n) instead of O(n^2).
    """
    a = decode_mono(reference, rate, seconds)
    b = decode_mono(other, rate, seconds)
    if min(a.size, b.size) < 2 or not (np.isfinite(a).all() and np.isfinite(b).all()):
        raise ValueError("insufficient or nonfinite audio signal")
    a = a - a.mean()
    b = b - b.mean()
    strength = float(np.linalg.norm(a) * np.linalg.norm(b))
    if strength <= 1e-12:
        raise ValueError("no varying audio signal for alignment")
    n = 1 << int(np.ceil(np.log2(len(a) + len(b) - 1)))
    corr = np.fft.irfft(np.fft.rfft(b, n) * np.conj(np.fft.rfft(a, n)), n)
    corr = np.concatenate([corr[-(len(a) - 1):], corr[: len(b)]])  # lags -(len(a)-1) .. len(b)-1
    lag = int(np.argmax(corr)) - (len(a) - 1)
    norm = float(corr.max() / strength)
    return lag / rate, norm
