"""Generate synthetic media and exercise every CLI command. Run from the repo root."""
import sys
from pathlib import Path

from mpqa.cli import main
from tests.media import indexed_clip, noise_wav, tagged_h264


def demo(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=False)
    tagged = tagged_h264(out / "tagged.mov")
    src = indexed_clip(out / "source.mkv", 96)
    revision = indexed_clip(out / "revision.mkv", 96, replacement={i: i + 70 for i in range(12, 17)})
    ref = noise_wav(out / "reference.wav")
    late = noise_wav(out / "delayed.wav", delay_ms=125)
    edl = out / "cuts.csv"
    edl.write_text(
        "shot,source_file,source_fps,src_in_frame,src_out_frame,tl_in,tl_out,timeline_fps,speed\n"
        "normal,source.mkv,24000/1001,1,13,0,12,24000/1001,1\n"
        "fast,source.mkv,24000/1001,20,44,12,24,24000/1001,2\n"
        "hold,source.mkv,24000/1001,50,56,24,36,24000/1001,1/2\n",
        encoding="utf-8",
    )
    commands = [
        ["qa", tagged, "--frames", 48, "--fps", 24, "--size", "320x180", "--lufs", -23,
         "--md", out / "qa.md", "--json", out / "qa.json"],
        ["edl", edl, "--render", out / "shots"],
        ["compare", src, revision],
        ["sync", ref, late],
    ]
    for args in commands:
        if code := main([str(arg) for arg in args]):
            raise SystemExit(code)
    if main(["qa", str(tagged), "--frames", "47"]) != 1:
        raise RuntimeError("negative control did not reject a wrong frame count")
    print("Demo passed, including the intentional frame-count failure.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python -m examples.demo NEW_OUTPUT_DIR")
    demo(Path(sys.argv[1]))
