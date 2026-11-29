# Development plan for Laptop Lite

The first release target is a reproducible 39-frame, 640x384 clip that passes the video and audio checks on the 16 GB Windows laptop with its 4 GiB RTX 3050 Ti. Use native Windows for the first measurements. Keep Docker as the second deployment target.

| Milestone | Status | Completion evidence |
| --- | --- | --- |
| 1. Lightweight orchestration | Delivered | A native one-shot worker and Docker planner consume durable jobs and exit. A 39-frame smoke plan succeeds with the pinned upstream wrapper. |
| 2. Model inventory | Delivered | The native worker and inventory command resolve the same model folder. A quick scan checks file sizes. Optional streaming SHA-256 detects same-length corruption. |
| 3. First accepted native clip | Engine and ffprobe verified, waiting for weights | The native CUDA engine enumerated the target GPU and ffprobe passed the sample media checks. Verify all four weights, then run the 39-frame baseline. Retain the accepted AVI, audio and frame checks, engine hash, gate verdict, logs, elapsed time and peak sampled VRAM. |
| 4. Measure and tune | After the baseline | Record host RAM, paging, GPU memory, stage times and quality for one cold and two warm runs at fixed input. Test one change against the measured bottleneck. Keep a new default only if it improves repeatable timing and passes the same checks. |
| 5. Establish the supported range | After repeatable 39-frame results | Repeat at 56 frames. Try 141 and 209 only while preceding profiles pass without sustained paging. Publish the largest accepted profile with its measured resource usage. |
| 6. Verify the GPU container | CUDA worker base verified | GPU memory access, planning and synthetic media checks passed in the runtime environment. The patched SM 86 engine build and a comparison against an accepted native render remain open. |

On November 29, 2026 the inventory found all four manifest entries missing from the configured native model directory. They total 31,473,112,040 bytes on disk. Existing installations can be selected with VT_MODEL_DIR. The quick scan reads filesystem metadata. Full verification reads each size-matched file sequentially in 1 MiB chunks and can be run once when provisioning weights. [Benchmark protocol](benchmark.md)

The worker now saves ffprobe stream evidence in each probed render's media-check.json and checks the decoded frame count against the submitted request. The first accepted baseline and its GPU measurements are still outstanding.
