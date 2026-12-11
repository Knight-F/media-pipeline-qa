# Media Pipeline QA

A Python/FFmpeg tool for answering three questions about a render: Did it meet the delivery spec? Did these cuts use the intended source frames? What changed between revisions?

## Run it

Requires Python 3.11+ and `ffmpeg`/`ffprobe` on PATH. The demo and tests use FFV1, libx264 and FFmpeg's `ebur128` and `signalstats` filters. Local verification used FFmpeg 8.1.2. The [GitHub Actions workflow](https://github.com/Knight-F/media-pipeline-qa/actions/workflows/tests.yml) also runs the tests and demo on Linux.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install '.[test]'
make test PYTHON=python
make demo PYTHON=python
```

The demo creates `build/demo/` and refuses to reuse it (`make demo OUT=build/run-2 PYTHON=python` for a repeat). It generates all fixtures from scratch, writes JSON and Markdown QA reports, renders three 12-frame cuts, identifies unchanged ranges 0–11 and 17–95, and recovers a +125 ms synthetic delay. It also intentionally fails a 47-frame expectation on a 48-frame clip and requires the failure status.

## Commands

```sh
mpqa qa render.mov --frames 48 --fps 24 --size 320x180 --lufs -23 --json report.json
mpqa edl cuts.csv --render new-output-dir
mpqa compare baseline.mkv revision.mkv
mpqa sync reference.wav candidate.wav
```

- **`qa`:** decoded frame count, timestamp-grid check (with time-base tolerance), optional frame-rate and size targets, BT.709 metadata, integrated loudness, true peak, reported A/V stream spans, mean-luma jumps, and SHA-256. A reported check failure exits `1`; invalid input or a tool error exits `2`. `SKIP` is not a pass; consumers with mandatory checks must enforce their own skip policy.
- **`edl`:** CSV header: `shot,source_file,source_fps,src_in_frame,src_out_frame,tl_in,tl_out,timeline_fps,speed`. All indices are zero-based and ranges are half-open. Source paths are relative to the CSV. Validation checks contiguity and span arithmetic. Rendering also checks source timestamps and bounds, selects by decoded frame index, resets timing, and verifies decoded output counts. One positive rate per timeline, shared by all sources; integer skips and reciprocal integer holds only. Outputs are silent FFV1 in Matroska. No fades, interpolation, audio conform, or VFR support.
- **`compare`:** FFmpeg `framemd5` detects equal decoded frame payloads; RGB PSNR measures per-frame pixel distance on equal-size, equal-count files. Equal ordinal positions are assumed; this is not a timestamp or audio comparison. Changes are reported, not treated as errors.
- **`sync`:** FFT cross-correlation estimates relative audio lag on the first 30 seconds of decoded mono at 8 kHz. Positive means the candidate lags the reference. Repetitive or unrelated signals can yield ambiguous estimates. It does not measure lip sync.

Not every check is a creative or delivery approval. BT.709 tags don't validate the grade; stream spans don't prove audio alignment; mean-luma jumps aren't a photosensitivity test. Human viewing and listening are separate.

## Evidence and contribution

- [GRIMOIRE: targeted re-render and frame verification](case-studies/grimoire.md)
- [Cycles: measured CPU/GPU benchmark and what wasn't measured](case-studies/cloud-benchmark.md)

The production workflow owner defined edit constraints, acceptance criteria and approval gates. Coding agents implemented substantial portions of the production tools and this portfolio adaptation. This repo separates executable synthetic tests from historical production claims. It contains no production assets, private machine paths or account data. Public release and licensing are separate owner decisions.

Implementation references: [FFmpeg filter documentation](https://ffmpeg.org/ffmpeg-filters.html) and [FFprobe documentation](https://ffmpeg.org/ffprobe.html).
