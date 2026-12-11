"""Frame-exact cutting from an edit decision list (EDL).

EDL CSV columns:
    shot, source_file, source_fps, src_in_frame, src_out_frame, tl_in, tl_out, timeline_fps[, speed]
Frame ranges are half-open: [in, out).

Decode from the start, select by decoded frame ordinal, and retime to an exact
rational clock. Only same-rate CFR sources and integer skips/holds are supported.
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from . import checks, probe


@dataclass
class Shot:
    shot: str
    source_file: str
    source_fps: Fraction
    src_in: int
    src_out: int
    tl_in: int
    tl_out: int
    timeline_fps: Fraction
    speed: Fraction = Fraction(1)

    @property
    def length(self) -> int:
        return self.tl_out - self.tl_in


def load(path: str | Path) -> list[Shot]:
    shots = []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if not row.get("shot") or row["shot"].startswith("#"):
                continue
            shots.append(Shot(row["shot"], str((Path(path).resolve().parent / row["source_file"]).resolve()), Fraction(row["source_fps"]),
                              int(row["src_in_frame"]), int(row["src_out_frame"]),
                              int(row["tl_in"]), int(row["tl_out"]), Fraction(row["timeline_fps"]),
                              Fraction(row.get("speed") or "1")))
    return shots


def validate(shots: list[Shot], check_files: bool = True) -> list[str]:
    """Return every problem found (empty list = valid). Validation never stops at the first error."""
    if not shots:
        return ["EDL has no shots"]
    errors, cursor = [], 0
    for s in shots:
        if s.tl_in != cursor:
            kind = "gap" if s.tl_in > cursor else "overlap"
            errors.append(f"{s.shot}: {kind}: tl_in {s.tl_in} != previous tl_out {cursor}")
        if s.length <= 0:
            errors.append(f"{s.shot}: empty or negative length")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", s.shot):
            errors.append(f"{s.shot!r}: invalid shot name")
        if s.src_in < 0 or s.src_out <= s.src_in:
            errors.append(f"{s.shot}: invalid source range")
        if s.source_fps <= 0 or s.timeline_fps != s.source_fps or s.timeline_fps != shots[0].timeline_fps:
            errors.append(f"{s.shot}: source and timeline must share one positive frame rate")
        if s.speed <= 0 or (s.speed.denominator != 1 and s.speed.numerator != 1):
            errors.append(f"{s.shot}: speed must be a positive integer or its reciprocal")
        if s.src_out - s.src_in != s.length * s.speed:
            errors.append(f"{s.shot}: source span does not match timeline length × speed")
        if check_files and not Path(s.source_file).is_file():
            errors.append(f"{s.shot}: missing source file")
        cursor = s.tl_out
    return errors


def select_filter(s: Shot) -> str:
    """Select by zero-based ordinal; retime on a rational clock."""
    fps = s.timeline_fps
    trim = f"trim=start_frame={s.src_in}:end_frame={s.src_out}"
    # One media clock tick per frame, so the integer frame number is the PTS.
    clock = f"settb=expr={1 / fps}"
    if s.speed >= 1:
        return f"{trim},select='not(mod(n,{s.speed.numerator}))',{clock},setpts=N"
    # Put each source frame at the beginning of its output hold. One cloned
    # sentinel supplies an EOF timestamp beyond the last required output frame.
    hold = s.speed.denominator
    return (f"{trim},{clock},setpts=N*{hold},tpad=stop=1:stop_mode=clone,"
            f"setpts=N*{hold},fps={fps}:round=near:start_time=0")


def render_shot(s: Shot, dst: str | Path, source_counts: dict[str, int] | None = None) -> int:
    """Verify CFR, render losslessly and assert the decoded output count."""
    from dataclasses import replace

    problems = validate([replace(s, tl_in=0, tl_out=s.length)])
    if problems:
        raise ValueError("; ".join(problems))
    cache = {} if source_counts is None else source_counts
    if s.source_file not in cache:
        result = checks.check_cfr(s.source_file, s.source_fps)
        if result.status != "PASS":
            raise ValueError(f"{s.shot}: source is not verified CFR: {result.detail}")
        cache[s.source_file] = probe.decoded_frame_count(s.source_file)
    if s.src_out > cache[s.source_file]:
        raise ValueError(f"{s.shot}: source range exceeds decoded frame count")
    cmd = ["ffmpeg", "-v", "error", "-xerror", "-n", "-i", str(Path(s.source_file).resolve()),
           "-map", "0:v:0", "-vf", select_filter(s), "-frames:v", str(s.length), "-an",
           "-r", str(s.timeline_fps), "-fps_mode", "cfr", "-c:v", "ffv1", str(Path(dst).absolute())]
    probe.require_success(probe.run(cmd))
    got = probe.decoded_frame_count(dst)
    if got != s.length:
        raise RuntimeError(f"{s.shot}: rendered {got} frames, expected {s.length}")
    return got
