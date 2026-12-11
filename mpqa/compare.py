"""Compare two renders frame by frame.

Two different questions, two different tools:
- "Is this range untouched?"  -> framemd5: an MD5 of each decoded frame. Equal hash = bit-identical pixels.
- "Is this range close enough?" -> PSNR on decoded RGB. Used for ranges that were re-encoded on purpose.

Frames are streamed two at a time through a pipe, so a 4K master never needs to fit in memory.
"""
from __future__ import annotations

import math
import subprocess
from contextlib import closing
from itertools import islice, zip_longest
from pathlib import Path

import numpy as np

from . import probe


def framemd5(path: str | Path) -> list[str]:
    """Per-frame MD5 of the decoded video stream."""
    r = probe.run(["ffmpeg", "-v", "error", "-xerror", "-i", str(Path(path).resolve()), "-map", "0:v:0", "-fps_mode", "passthrough", "-f", "framemd5", "-"])
    return [line.split(",")[-1].strip() for line in probe.require_success(r).splitlines() if line and not line.startswith("#")]


def identical_ranges(a: list[str], b: list[str]) -> list[tuple[int, int]]:
    """Inclusive 0-based frame ranges where both hash lists agree."""
    ranges, start = [], None
    for i, same in enumerate(x == y for x, y in zip(a, b)):
        if same and start is None:
            start = i
        elif not same and start is not None:
            ranges.append((start, i - 1))
            start = None
    if start is not None:
        ranges.append((start, min(len(a), len(b)) - 1))
    return ranges


def psnr(x: np.ndarray, y: np.ndarray, peak: float = 255.0) -> float:
    """Peak signal-to-noise ratio in dB. math.inf for identical frames."""
    mse = float(np.mean((x.astype(np.float64) - y.astype(np.float64)) ** 2))
    return math.inf if mse == 0 else 10 * math.log10(peak ** 2 / mse)


def _frames(path: str | Path, width: int, height: int):
    cmd = ["ffmpeg", "-v", "error", "-xerror", "-noautorotate", "-i", str(Path(path).resolve()),
           "-map", "0:v:0", "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        assert proc.stdout is not None
        size = width * height * 3
        try:
            while buf := proc.stdout.read(size):
                if len(buf) != size:
                    raise RuntimeError("partial decoded frame")
                yield np.frombuffer(buf, np.uint8).reshape(height, width, 3)
            if proc.wait() != 0:
                raise RuntimeError("FFmpeg frame decode failed")
        finally:
            if proc.poll() is None:
                proc.kill()


def psnr_per_frame(a: str | Path, b: str | Path) -> list[float]:
    """PSNR of every frame of `a` against the same-index frame of `b` (both must share a resolution)."""
    va = probe.first_stream(probe.ffprobe_json(a), "video")
    vb = probe.first_stream(probe.ffprobe_json(b), "video")
    if not va or not vb:
        raise ValueError("both inputs need video")
    if (va["width"], va["height"]) != (vb["width"], vb["height"]):
        raise ValueError("resolutions differ; scale one first or compare a crop")
    w, h = va["width"], va["height"]
    scores = []
    with closing(_frames(a, w, h)) as left, closing(_frames(b, w, h)) as right:
        for x, y in zip_longest(left, right):
            if x is None or y is None:
                raise ValueError("decoded frame counts differ")
            scores.append(psnr(x, y))
    if not scores:
        raise ValueError("no decoded frames")
    return scores


def alignment_offset(a: str | Path, b: str | Path, search: int = 2) -> int:
    """Offset (in frames) of b relative to a that maximises mean PSNR over the first frames.

    A correctly aligned pair has a sharp peak at 0; a one-frame slip shows up as a peak at +/-1.
    """
    va = probe.first_stream(probe.ffprobe_json(a), "video")
    w, h = va["width"], va["height"]
    vb = probe.first_stream(probe.ffprobe_json(b), "video")
    if not vb or (vb["width"], vb["height"]) != (w, h) or not 0 <= search <= 8:
        raise ValueError("equal resolutions and a search window of 0 to 8 frames are required")
    with closing(_frames(a, w, h)) as left, closing(_frames(b, w, h)) as right:
        fa = list(islice(left, 24 + 2 * search))
        fb = list(islice(right, 24 + 2 * search))
    if min(len(fa), len(fb)) <= 2 * search:
        raise ValueError("insufficient frames for alignment estimate")
    best, best_score = 0, -1.0
    for off in range(-search, search + 1):
        pairs = [(fa[i], fb[i + off]) for i in range(search, len(fa) - search) if 0 <= i + off < len(fb)]
        score = float(np.mean([min(psnr(x, y), 100.0) for x, y in pairs]))
        if score > best_score:
            best, best_score = off, score
    return best
