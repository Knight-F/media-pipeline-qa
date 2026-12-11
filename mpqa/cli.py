"""Command line entry point: python -m mpqa <command> ...

  qa       VIDEO [--frames N] [--fps 24000/1001] [--size 1920x1080] [--lufs -14] [--json OUT] [--md OUT]
  compare  A B                 framemd5 identical ranges + PSNR summary
  edl      EDL.csv [--render OUTDIR]   validate, optionally render every shot frame-exact
  sync     REFERENCE OTHER      audio offset by cross-correlation
Exit code is 1 if any check FAILs, so it can gate a pipeline or CI job.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from fractions import Fraction
from pathlib import Path

from . import checks, compare, edl, sync


def cmd_qa(a) -> int:
    a.video = Path(a.video).resolve(strict=True)
    size = tuple(int(x) for x in a.size.lower().split("x")) if a.size else None
    if size and (len(size) != 2 or min(size) <= 0):
        raise ValueError("size must be WIDTHxHEIGHT with positive dimensions")
    fps = Fraction(a.fps) if a.fps is not None else None
    if (fps is not None and fps <= 0) or (a.frames is not None and a.frames <= 0):
        raise ValueError("frames and fps must be positive")
    if a.lufs is not None and not math.isfinite(a.lufs):
        raise ValueError("loudness target must be finite")
    outputs = [Path(p) for p in (a.md, a.json) if p]
    if len({p.resolve() for p in outputs}) != len(outputs) or any(p.exists() or p.is_symlink() for p in outputs):
        raise ValueError("report destinations must be distinct and new")
    results = checks.run_all(a.video, a.frames, fps, size, a.lufs,
                             require_bt709=not a.no_bt709)
    md = checks.to_markdown(a.video, results)
    print(md)
    if a.md:
        with Path(a.md).open("x", encoding="utf-8") as report:
            report.write(md)
    if a.json:
        with Path(a.json).open("x", encoding="utf-8") as report:
            json.dump([c.to_dict() for c in results], report, indent=2)
    return 1 if any(c.status == "FAIL" for c in results) else 0


def cmd_compare(a) -> int:
    ha, hb = compare.framemd5(a.a), compare.framemd5(a.b)
    print(f"frames: {len(ha)} vs {len(hb)}")
    if not ha or len(ha) != len(hb):
        raise ValueError("comparison requires equal, nonzero frame counts")
    scores = compare.psnr_per_frame(a.a, a.b)
    for lo, hi in compare.identical_ranges(ha, hb):
        print(f"bit-identical: f{lo}-f{hi} ({hi - lo + 1} frames)")
    finite = [s for s in scores if math.isfinite(s)]
    print(f"PSNR: {len(scores) - len(finite)} identical frames; changed frames min {min(finite):.2f} dB" if finite
          else "PSNR: every frame identical")
    return 0


def cmd_edl(a) -> int:
    shots = edl.load(a.edl)
    errors = edl.validate(shots)
    for e in errors:
        print("ERROR", e)
    if errors:
        return 1
    print(f"{len(shots)} shots, {shots[-1].tl_out} frames, EDL valid")
    if a.render:
        out = Path(a.render)
        out.mkdir(parents=True, exist_ok=False)  # never overwrite a previous render
        source_counts: dict[str, int] = {}
        for i, s in enumerate(shots, 1):
            n = edl.render_shot(s, out / f"{i:03d}_{s.shot}.mkv", source_counts)
            print(f"{s.shot}: {n} frames OK")
    return 0


def cmd_sync(a) -> int:
    lag, peak = sync.offset_seconds(a.reference, a.other)
    print(f"offset {lag * 1000:+.1f} ms (correlation {peak:.3f})")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="mpqa", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    q = sub.add_parser("qa")
    q.add_argument("video"); q.add_argument("--frames", type=int); q.add_argument("--fps")
    q.add_argument("--size"); q.add_argument("--lufs", type=float); q.add_argument("--no-bt709", action="store_true")
    q.add_argument("--json"); q.add_argument("--md")
    c = sub.add_parser("compare"); c.add_argument("a"); c.add_argument("b")
    e = sub.add_parser("edl"); e.add_argument("edl"); e.add_argument("--render")
    s = sub.add_parser("sync"); s.add_argument("reference"); s.add_argument("other")
    a = p.parse_args(argv)
    try:
        return {"qa": cmd_qa, "compare": cmd_compare, "edl": cmd_edl, "sync": cmd_sync}[a.cmd](a)
    except (OSError, ValueError, RuntimeError, KeyError, ArithmeticError) as exc:
        print(f"mpqa: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
