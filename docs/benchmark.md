# RTX 3050 Ti benchmark protocol

Start with text-to-video, 640x384, 39 frames, seed 42 and the pinned six-step upstream profile. Use the same prompt for every paired run. Record AC power, laptop performance mode, driver, engine SHA-256, model manifest, execution backend and Docker memory limit if applicable and free host RAM. Keep unrelated GPU workloads stable. Preserve the upstream f32 compute policy and untiled VAE for the baseline.

1. Run a plan and inspect worker.log for the expected shape, precision and stage count.
2. Run a fresh renderer with the weights on SSD. Start a GPU trace before submission. On PowerShell use the command below in a second terminal. Stop with Ctrl+C after the wrapper finishes.
3. Read wrapper wall time and exit code from the job's timing.json. Use stage logs for model load, diffusion and decode times. Keep queue wait separate. Record validation time separately where timestamps permit. Mark unavailable fields as unknown. Record host paging and Docker memory using Resource Monitor and docker stats.
4. Repeat the same render twice with a warm file cache. Report individual times and the warm median. Keep cold-cache and warm-cache results separate.
5. Inspect video dimensions, frame count, audio, texture, motion and final frames. Archive the upstream quality verdict. Compare frame and audio content for changes expected to preserve exact output.
6. Increase to 56, then 141 and 209 frames only after the preceding profile passes. Compare stock and patched engines at the same dimensions and frame count. Change one parameter per comparison. Keep the fastest repeatable accepted setting within the observed memory envelope.

```powershell
nvidia-smi --query-gpu=timestamp,memory.used,utilization.gpu,temperature.gpu,clocks.sm,power.draw --format=csv -lms 500 -f gpu-trace.csv
```

For the Windows run, start the host sampler in another PowerShell terminal before launching the worker. Use a fresh CSV path for each run and press Ctrl+C after the job finishes.

```powershell
.\tools\sample-host-memory.ps1 | Export-Csv -NoTypeInformation -NoClobber -Path host-memory.csv
```

The CSV records UTC timestamps, system-wide physical memory, commit charge, and pages read and written per second. Use the maximum sampled physical memory in use and minimum available memory when reporting the run. Other processes and file-backed reads contribute to these counters. The sampler waits one second between queries by default. Use the timestamps for the actual interval.

For each run retain job ID, exact input, cold/warm designation, elapsed seconds, accepted frames per elapsed second, peak sampled VRAM, peak RAM, paging behavior, temperatures, gate verdict and output path. A 500 ms trace can miss short allocation peaks. Report a failed run with its stage and log. Repeated allocation failures, thermal throttling or paging call for a shorter profile or a host-memory experiment before further tuning.

## Laptop Lite planning comparison

The pinned Windows wrapper planned 39 frames as 2,880 tokens and 56 frames as 4,080 tokens. Both used 640x384, seed 42, the same sailboat prompt, a single stage and f32 compute on the detected 4,096 MiB GPU. The shorter clip reduces the token count by 29.4%. This measures the input workload. Wall time, peak host memory, peak VRAM and quality still need a real render. The prior Docker planner used 16.33 MiB in an idle sample, excluding the Docker VM. The native one-shot worker exits after the job, releasing its process memory.

## Native setup verified on November 29, 2026

The Windows installer at VideoTurko revision `79c024fc076ac1babee8a9277052515809e501d6` selected `stock_cuda12` for Ampere. The installed sd-cli.exe has SHA-256 `add0215fec1e081d81c212617aa32735cc5f19d9a593223109784cd309ad6d46`. Its device listing loaded the CUDA backend and identified the RTX 3050 Ti Laptop GPU as CUDA0 with compute capability 8.6. Native ffprobe 9.0.2 and the worker's media check accepted a synthetic 39-frame AVI with audio and rejected a 38-frame AVI for the same request.

With that engine selected, the native wrapper planned 39, 56, 141 and 209 frames at 2,880, 4,080, 10,080 and 14,880 tokens respectively. All four plans selected one stage and f32. The stock engine lacks the patched latent handoff used by the Linux profile. Model inventory still reported four missing files, so these checks establish setup and scheduling only. Two host samples taken outside a render saw 1.91 and 2.33 GiB available RAM out of 15.75 GiB. Recheck headroom immediately before the baseline.

## Docker runtime verification on November 29, 2026

The `worker-base` target uses the same CUDA 12.6.3 runtime, worker, pinned wrapper and media tools as the final renderer. To reproduce this stage from a prepared checkout, run `docker build --target worker-base -f deploy/Dockerfile.cuda -t localvideoorch-worker-base:local .`. The final `runtime` target adds the patched engine.

On this laptop, a container started with `--gpus device=0` allocated 4 KiB through the CUDA runtime, filled it on the GPU and verified all bytes after copying them back. An isolated queue and one-shot worker planned the 39-frame, seed-42 request. The media checker decoded a synthetic 39-frame AVI at 640x384 with audio. The upstream OpenCV script reported 39 frames, noise 0.61 and mean flow 0.78. These checks exercised GPU access, planning and media validation. Inference throughput and output quality still require the weights and compiled engine.

The Docker build context contained the pinned patch set and passed its SHA-256 manifest check. The installed Windows engine and local job artifacts were excluded. Free physical memory on Windows dropped to about 1 GiB during the runtime build. The Linux build script estimates 3–4 GB per CUDA compilation job, so compilation remains pending on a host with more available memory.
