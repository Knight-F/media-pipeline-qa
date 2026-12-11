"""End-to-end tests on synthetic media generated per test run (see tests/media.py)."""
from __future__ import annotations

import math
from fractions import Fraction
from pathlib import Path

import pytest

from mpqa import checks, cli, compare, edl, probe, sync

from . import media


# ---------- probe / basic checks ----------

def test_frame_count_and_cfr_on_ntsc_rate(tmp_path: Path):
    clip = media.indexed_clip(tmp_path / "src.mkv", 48, "24000/1001")
    assert probe.decoded_frame_count(clip) == 48
    result = checks.check_cfr(clip, Fraction(24000, 1001))
    assert result.status == "PASS", result.detail


def test_vfr_is_detected(tmp_path: Path):
    clip = media.vfr_clip(tmp_path / "vfr.mp4")
    result = checks.check_cfr(clip)
    assert result.status == "FAIL", result.detail


def test_bt709_tags(tmp_path: Path):
    assert checks.check_bt709_tags(media.tagged_h264(tmp_path / "t.mov", tags=True)).status == "PASS"
    assert checks.check_bt709_tags(media.tagged_h264(tmp_path / "u.mov", tags=False)).status == "FAIL"


def test_true_peak_of_known_sine(tmp_path: Path):
    clip = media.tagged_h264(tmp_path / "s.mov", seconds=3, audio_db=-6)
    lufs, peak = checks.measure_loudness(clip)
    assert lufs is not None and peak is not None
    assert -6.8 < peak < -5.2, peak          # a -6 dBFS sine peaks at about -6 dBTP
    assert checks.check_loudness(clip, None, max_true_peak=-1.0)[1].status == "PASS"
    hot = media.tagged_h264(tmp_path / "hot.mov", seconds=3, audio_db=0)
    assert checks.check_loudness(hot, None, max_true_peak=-1.0)[1].status == "FAIL"


def test_run_all_gate_and_cli_exit_code(tmp_path: Path):
    clip = media.tagged_h264(tmp_path / "ok.mov", seconds=2, fps="24")
    results = checks.run_all(clip, expect_frames=48, fps=Fraction(24), size=(320, 180))
    failed = [c for c in results if c.status == "FAIL"]
    assert not failed, failed
    assert cli.main(["qa", str(clip), "--frames", "48"]) == 0
    assert cli.main(["qa", str(clip), "--frames", "47"]) == 1     # wrong expectation must fail the gate


# ---------- frame-exact EDL cutting ----------

def _edl(tmp_path: Path, src: Path, rows: list[tuple]) -> Path:
    lines = ["shot,source_file,source_fps,src_in_frame,src_out_frame,tl_in,tl_out,timeline_fps,speed"]
    lines += [f"{name},{src},24000/1001,{si},{so},{ti},{to},24000/1001,{spd}" for name, si, so, ti, to, spd in rows]
    path = tmp_path / "EDL.csv"
    path.write_text("\n".join(lines) + "\n")
    return path


def test_edl_validation_catches_gap_overlap_and_span(tmp_path: Path):
    src = media.indexed_clip(tmp_path / "src.mkv", 10)
    bad = _edl(tmp_path, src, [("a", 0, 10, 0, 10, 1), ("b", 0, 10, 12, 22, 1), ("c", 0, 10, 20, 30, 1), ("d", 0, 5, 30, 40, 1)])
    errors = edl.validate(edl.load(bad))
    assert any("gap" in e for e in errors)
    assert any("overlap" in e for e in errors)
    assert any("source span" in e for e in errors)


@pytest.mark.parametrize("src_in,src_out,length,speed", [
    (37, 61, 24, "1"),     # plain cut deep into the file (seek + exact select)
    (10, 58, 24, "2"),     # 2x speed-up: every second source frame, no blending
    (100, 112, 24, "0.5"), # half speed: each source frame held exactly twice
])
def test_edl_render_is_frame_exact(tmp_path: Path, src_in, src_out, length, speed):
    src = media.indexed_clip(tmp_path / "src.mkv", 200)
    path = _edl(tmp_path, src, [("s1", src_in, src_out, 0, length, speed)])
    shot = edl.load(path)[0]
    assert edl.validate([shot]) == []
    out = tmp_path / "out.mkv"
    assert edl.render_shot(shot, out) == length
    got = [media.source_index(m) for m in media.frame_means(out)]
    step = Fraction(speed)
    expected = [src_in + int(i * step) for i in range(length)]
    assert got == expected


# ---------- comparison ----------

def test_framemd5_finds_untouched_ranges_and_psnr(tmp_path: Path):
    a = media.indexed_clip(tmp_path / "a.mkv", 30)
    # Generate the replacement at the intended output positions; select cannot reorder frames.
    b = media.indexed_clip(tmp_path / "b.mkv", 30, replacement={i: i + 30 for i in range(10, 15)})
    ranges = compare.identical_ranges(compare.framemd5(a), compare.framemd5(b))
    assert ranges == [(0, 9), (15, 29)]
    scores = compare.psnr_per_frame(a, b)
    assert all(math.isinf(s) for s in scores[:10]) and all(math.isfinite(s) for s in scores[10:15])


def test_alignment_offset_detects_one_frame_slip(tmp_path: Path):
    a = media.indexed_clip(tmp_path / "a.mkv", 40)
    media.ff("-i", str(a), "-vf", "select='gte(n\\,1)',setpts=N/(24000/1001)/TB", "-c:v", "ffv1", str(tmp_path / "b.mkv"))
    assert compare.alignment_offset(a, tmp_path / "b.mkv") == -1
    assert compare.alignment_offset(a, a) == 0


# ---------- audio sync ----------

def test_cross_correlation_measures_delay(tmp_path: Path):
    ref = media.noise_wav(tmp_path / "ref.wav")
    late = media.noise_wav(tmp_path / "late.wav", delay_ms=125)
    lag, peak = sync.offset_seconds(ref, late)
    assert abs(lag - 0.125) < 0.002, lag
    assert peak > 0.9
    lag0, _ = sync.offset_seconds(ref, ref)
    assert lag0 == 0


def test_empty_edl_is_rejected():
    assert edl.validate([])


def test_media_without_video_fails_as_a_cli_error(tmp_path, capsys):
    assert cli.main(["qa", str(media.noise_wav(tmp_path / "sound.wav"))]) != 0
    assert "video" in capsys.readouterr().err


def test_qa_report_cannot_overwrite_input(tmp_path):
    path = media.tagged_h264(tmp_path / "input.mov")
    before = probe.sha256(path)
    assert cli.main(["qa", str(path), "--json", str(path)]) != 0
    assert probe.sha256(path) == before


def test_one_frame_does_not_prove_cfr(tmp_path):
    clip = media.indexed_clip(tmp_path / "single.mkv", 1)
    assert checks.check_cfr(clip).status != "PASS"


def test_edl_rejects_unsafe_shot_name(tmp_path):
    src = media.indexed_clip(tmp_path / "src.mkv", 10)
    path = _edl(tmp_path, src, [("../escape", 0, 10, 0, 10, 1)])
    assert any("shot name" in e for e in edl.validate(edl.load(path)))


def test_edl_relative_path_resolves_from_csv(tmp_path):
    src = media.indexed_clip(tmp_path / "src.mkv", 10)
    path = _edl(tmp_path, Path(src.name), [("safe", 0, 10, 0, 10, 1)])
    assert edl.validate(edl.load(path)) == []


def test_compare_refuses_to_score_truncated_video(tmp_path):
    a = media.indexed_clip(tmp_path / "a.mkv", 10)
    b = media.indexed_clip(tmp_path / "b.mkv", 9)
    with pytest.raises(ValueError, match="frame counts"):
        compare.psnr_per_frame(a, b)


def test_silent_audio_has_no_reliable_offset(tmp_path):
    a = media.noise_wav(tmp_path / "ref.wav")
    b = tmp_path / "silent.wav"
    media.ff("-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-t", "1", str(b))
    with pytest.raises(ValueError, match="signal"):
        sync.offset_seconds(a, b)
