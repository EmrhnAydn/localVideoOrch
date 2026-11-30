# Development plan for Laptop Lite

The first release target is a reproducible 39-frame, 640x384 clip that passes the video and audio checks on the 16 GB Windows laptop with its 4 GiB RTX 3050 Ti. Use native Windows for the first measurements. Keep Docker as the second deployment target.

| Milestone | Status | Completion evidence |
| --- | --- | --- |
| 1. Lightweight orchestration | Delivered | A native one-shot worker and Docker planner consume durable jobs and exit. A 39-frame smoke plan succeeds with the pinned upstream wrapper. |
| 2. Model inventory | Delivered | The native worker and inventory command resolve the same model folder. A quick scan checks file sizes. Optional streaming SHA-256 detects same-length corruption. |
| 3. First accepted native clip | Delivered | Three independent one-shot jobs produced the same 39-frame AVI with audio. All three passed the upstream quality gate and the decoded-frame check. |
| 4. Measure and tune | Baseline measured | First launch took 360.281 s. The two warm repeats took 268.891 and 156.421 s. Starting host memory and cache residency varied. Sampling dominated inference time. Keep the measured stock profile. |
| 5. Establish the supported range | 39 frames verified on this host | Available physical memory fell to 2–14 MiB during these runs. Apply the benchmark stop rule here. Revisit 56, then 141 and 209 frames when the host can sustain the preceding run without memory pressure. |
| 6. Verify the GPU container | Delivered | The patched SM 86 engine built and completed the same 39-frame, seed-42 job in 1,404.671 s. The upstream gate and independent audio/video checks passed. Both decoded streams differed from the Windows stock output. |

All four weights were downloaded and verified against the pinned SHA-256 manifest on November 29, 2026. They occupy 31,473,112,040 bytes on SSD. Job IDs, stage timings, memory traces and the accepted output hash are described in the [benchmark record](benchmark.md).
