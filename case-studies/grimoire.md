# GRIMOIRE: Fixing a render without rebuilding the whole shot

A mark on a turning page read as a heart instead of a spade. Camera projection isolated two causes: a local 180-degree turn inverted the silhouette in screen space, and the stem's Skin modifier produced faces with zero measured area. A compositing overlay could add a new shape, but it could not remove the old emission baked into the moving page.

The production team removed the turn and rebuilt the stem as part of the connected mesh. It re-rendered only frames 144–192 (49 frames, 1-based inclusive), the visible defect window. The opening and audio also changed in separate passes; this was not a master with only 49 changed frames.

The internal QA report records 246 decoded frames at 24000/1001 fps. Decoded-frame hashes matched across all 102 frames in the two untouched ranges. Re-encoded ranges containing the same content were checked separately: the reported minimum PSNR was 46.1 dB across the two listed same-content regions. These metrics do not establish aesthetic quality or equivalent audio. They answer whether intended regions stayed the same or close after re-encoding.

These are historical measurements from a private production report, not fresh results from this repo. No production scene, footage, stills, or audio is included. `make demo` reproduces the verification pattern with 96 synthetic frames, five intentionally replaced frames, and two known unchanged ranges.
