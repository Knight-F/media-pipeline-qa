"""Thin, explicit wrappers around ffprobe/ffmpeg.

Every function here shells out to the real tools and parses their output.
Nothing is cached and nothing is guessed: if ffprobe can't read a field,
callers get None and must decide what that means.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from fractions import Fraction
from pathlib import Path


def run(cmd: list[str]) -> subprocess.CompletedProcess:
    """Run a command and capture text output (never raises on non-zero exit)."""
    return subprocess.run(cmd, capture_output=True, text=True)


def require_success(result: subprocess.CompletedProcess) -> str:
    if result.returncode != 0 or result.stderr.strip():
        raise RuntimeError(result.stderr.strip()[-500:] or f"command exited {result.returncode}")
    return result.stdout


def ffprobe_json(path: str | Path) -> dict:
    """Full container + stream metadata as a dict."""
    return json.loads(require_success(run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(Path(path).resolve())])))


def first_stream(meta: dict, kind: str) -> dict | None:
    """First stream of a given codec_type ('video' or 'audio'), or None."""
    return next((s for s in meta["streams"] if s.get("codec_type") == kind), None)


def rate(text: str | None) -> Fraction | None:
    """Parse an ffprobe rational like '24000/1001'. '0/0' means unknown."""
    if not text or text in ("0/0", "N/A"):
        return None
    return Fraction(text)


def decoded_frame_count(path: str | Path) -> int:
    """Count frames by actually decoding the stream (nb_frames in the header can lie)."""
    r = run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0",
             "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(Path(path).resolve())])
    return int(require_success(r).strip().strip(","))


def frame_timestamps(path: str | Path) -> list[float]:
    """Presentation timestamp (seconds) of every video frame, in decode order of output."""
    r = run(["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "frame=best_effort_timestamp_time", "-of", "csv=p=0", str(Path(path).resolve())])
    return [float(line.rstrip(",")) for line in require_success(r).splitlines() if line.strip()]


def sha256(path: str | Path, chunk: int = 1 << 20) -> str:
    """Streaming SHA-256 so large masters don't need to fit in memory."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()
