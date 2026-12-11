"""Objective QA checks for a rendered video.

Each check returns a Check(name, status, detail). Status is PASS, FAIL, INFO
or SKIP. A check that could not run is reported as SKIP, never as PASS:
a QA report must not claim a test that didn't happen.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from fractions import Fraction
from pathlib import Path

from . import probe


@dataclass
class Check:
    name: str
    status: str  # PASS | FAIL | INFO | SKIP
    detail: str

    def to_dict(self) -> dict:
        return asdict(self)


def _ok(name: str, passed: bool, detail: str) -> Check:
    return Check(name, "PASS" if passed else "FAIL", detail)


def check_decode(path: str | Path) -> Check:
    """Decode every packet. Any stderr output from ffmpeg at -v error is a failure."""
    r = probe.run(["ffmpeg", "-v", "error", "-i", str(Path(path).resolve()), "-f", "null", "-"])
    err = r.stderr.strip()
    return _ok("full decode", r.returncode == 0 and not err, err[:200] or "no decode errors")


def check_frame_count(path: str | Path, expected: int | None) -> Check:
    n = probe.decoded_frame_count(path)
    if expected is None:
        return Check("frame count", "INFO", f"{n} frames")
    return _ok("frame count", n == expected, f"{n} decoded, expected {expected}")


def cfr_report(timestamps: list[float], fps: Fraction, tolerance_s: float = 1e-4) -> tuple[bool, str]:
    """Constant frame rate means every PTS interval equals 1/fps (within tolerance).

    A header saying 24000/1001 proves nothing; the per-frame timestamps are the evidence.
    """
    if len(timestamps) < 2:
        return False, "fewer than 2 timestamps"
    expected = 1 / float(fps)
    intervals = [b - a for a, b in zip(timestamps, timestamps[1:])]
    phase = [abs(t - timestamps[0] - i * expected) for i, t in enumerate(timestamps)]
    worst = max(max(abs(d - expected) for d in intervals), max(phase))
    return all(d > 0 for d in intervals) and worst <= tolerance_s, (
        f"{len(intervals)} intervals, worst interval or grid error {worst * 1e6:.1f} us "
        f"(tolerance {tolerance_s * 1e6:.1f} us)")


def check_cfr(path: str | Path, fps: Fraction | None = None) -> Check:
    v = probe.first_stream(probe.ffprobe_json(path), "video")
    if not v:
        return Check("CFR", "FAIL", "no video stream")
    fps = fps or probe.rate(v.get("r_frame_rate"))
    tick = probe.rate(v.get("time_base"))
    if not fps or not tick:
        return Check("CFR", "FAIL", "missing frame rate or stream time base")
    return _ok("CFR", *cfr_report(probe.frame_timestamps(path), fps, float(tick) + 1.1e-6))


def check_fps(path: str | Path, fps: Fraction) -> Check:
    v = probe.first_stream(probe.ffprobe_json(path), "video")
    got = probe.rate(v.get("r_frame_rate"))
    return _ok("frame rate", got == fps, f"{got} (expected {fps})")


def check_resolution(path: str | Path, width: int, height: int) -> Check:
    v = probe.first_stream(probe.ffprobe_json(path), "video")
    return _ok("resolution", (v["width"], v["height"]) == (width, height), f"{v['width']}x{v['height']}")


def check_bt709_tags(path: str | Path) -> Check:
    """Untagged HD video gets interpreted as BT.601 by some players, which shifts colours."""
    v = probe.first_stream(probe.ffprobe_json(path), "video")
    tags = (v.get("color_primaries"), v.get("color_transfer"), v.get("color_space"))
    return _ok("BT.709 colour tags", tags == ("bt709", "bt709", "bt709"), "/".join(str(t) for t in tags))


def measure_loudness(path: str | Path) -> tuple[float | None, float | None]:
    """EBU R128 integrated loudness (LUFS) and true peak (dBTP) via ffmpeg's ebur128 filter."""
    r = probe.run(["ffmpeg", "-nostats", "-i", str(Path(path).resolve()), "-map", "a:0", "-af", "ebur128=peak=true", "-f", "null", "-"])
    if r.returncode or "Summary:" not in r.stderr:
        return None, None
    summary = r.stderr.rsplit("Summary:", 1)[-1]
    lufs = re.search(r"I:\s*(-?[\d.]+|-inf) LUFS", summary)
    peak = re.search(r"True peak:\s*Peak:\s*(-?[\d.]+|-inf) dBFS", summary)
    as_float = lambda m: float(m.group(1)) if m and m.group(1) != "-inf" else None
    return as_float(lufs), as_float(peak)


def check_loudness(path: str | Path, target_lufs: float | None, tolerance_lu: float = 1.0, max_true_peak: float = -1.0) -> list[Check]:
    lufs, peak = measure_loudness(path)
    out = []
    if target_lufs is None:
        out.append(Check("integrated loudness", "INFO", f"{lufs} LUFS"))
    else:
        out.append(_ok("integrated loudness", lufs is not None and abs(lufs - target_lufs) <= tolerance_lu,
                       f"{lufs} LUFS (target {target_lufs} +/- {tolerance_lu})"))
    out.append(_ok(f"true peak <= {max_true_peak} dBTP", peak is not None and peak <= max_true_peak, f"{peak} dBTP"))
    return out


def check_av_duration(path: str | Path) -> Check:
    """Audio and video should end within one frame of each other."""
    meta = probe.ffprobe_json(path)
    v, a = probe.first_stream(meta, "video"), probe.first_stream(meta, "audio")
    fps = probe.rate(v.get("r_frame_rate"))
    try:
        vd, ad = float(v["duration"]), float(a["duration"])
        vs, ass = float(v["start_time"]), float(a["start_time"])
    except (KeyError, TypeError, ValueError):
        return Check("A/V span within 1 frame", "SKIP", "stream starts or durations unavailable")
    start_delta, end_delta = abs(vs - ass), abs(vs + vd - ass - ad)
    return _ok("A/V span within 1 frame", bool(fps and max(start_delta, end_delta) <= 1 / float(fps)),
               f"start difference {start_delta:.3f}s, end difference {end_delta:.3f}s")


def check_flashes(path: str | Path, jump: float = 40.0, max_per_second: float = 3.0) -> Check:
    """Diagnostic only, not a photosensitivity safety test: count frame-to-frame jumps in mean luma (0-255) larger than `jump`."""
    r = probe.run(["ffmpeg", "-i", str(Path(path).resolve()), "-vf", "signalstats,metadata=print:key=lavfi.signalstats.YAVG", "-f", "null", "-"])
    y = [float(x) for x in re.findall(r"YAVG=([\d.]+)", r.stderr)]
    v = probe.first_stream(probe.ffprobe_json(path), "video")
    fps = probe.rate(v.get("r_frame_rate"))
    if r.returncode or not fps or len(y) < 2:
        return Check("mean-luma jumps", "SKIP", "insufficient samples or filter failed")
    seconds = len(y) / float(fps)
    flashes = sum(1 for p, q in zip(y, y[1:]) if abs(q - p) > jump)
    return _ok("mean-luma jumps", flashes / seconds <= max_per_second, f"{flashes} luma jumps > {jump} over {seconds:.1f}s")


def run_all(path: str | Path, expect_frames: int | None = None, fps: Fraction | None = None,
            size: tuple[int, int] | None = None, target_lufs: float | None = None,
            require_bt709: bool = True) -> list[Check]:
    """The standard delivery gate. Order: cheap metadata first, full decodes after."""
    meta = probe.ffprobe_json(path)
    if not probe.first_stream(meta, "video"):
        raise ValueError("input has no video stream")
    results = [check_decode(path), check_frame_count(path, expect_frames), check_cfr(path, fps)]
    if fps is not None:
        results.append(check_fps(path, fps))
    if size is not None:
        results.append(check_resolution(path, *size))
    if require_bt709:
        results.append(check_bt709_tags(path))
    results.append(check_flashes(path))
    if probe.first_stream(meta, "audio"):
        results += check_loudness(path, target_lufs)
        results.append(check_av_duration(path))
    else:
        results.append(Check("audio", "FAIL" if target_lufs is not None else "SKIP", "no audio stream"))
    results.append(Check("sha256", "INFO", probe.sha256(path)))
    return results


def to_markdown(path: str | Path, results: list[Check]) -> str:
    lines = [f"# Automated QA: {Path(path).name}", "", "| check | result | detail |", "|---|---|---|"]
    lines += [f"| {c.name} | {c.status} | {c.detail} |" for c in results]
    lines += ["", "Not automated (needs human review): creative intent, cut choice, typography, audio by ear."]
    return "\n".join(lines) + "\n"
