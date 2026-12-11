# Cycles: Measuring CPU vs. rented GPU before committing a render

A historical Blender benchmark used a seeded procedural scene with 18 mesh elements, 180 emissive particles, two lights, 12 Cycles samples, and denoising. The project log records:

| Test | Reported result |
| --- | --- |
| 640×360 CPU | 10.00 s |
| 640×360 RTX 4090 | 3.09 s (3.24× measured speedup) |
| 640×360 GPU vs. CPU pixels | 72.6 dB PSNR, not bit identity |
| 1920×1080 RTX 4090 | 10.89 s |
| 1920×1080 CPU | Not run; no measured 1080p speedup |
| Total reported provider spend | $0.063, including two failed hosts |

The useful decision was to compare the **same scene at the same resolution** before extrapolating. GPU render time alone excludes provisioning, transfer and failed-host overhead. A defensible repeat measures those separately and confirms the exact instance has been destroyed; a shutdown trap isn't proof.

This is a text-only account of private benchmark logs, not a price quote or a new benchmark. No provider credentials, instance identifiers, rental automation, or production assets are included. The toolkit demonstrates the comparison method locally on generated media; it does not rent GPUs.
