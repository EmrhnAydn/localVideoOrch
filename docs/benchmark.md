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

The pinned Windows wrapper planned 39 frames as 2,880 tokens and 56 frames as 4,080 tokens. Both used 640x384, seed 42, the same sailboat prompt, a single stage and f32 compute on the detected 4,096 MiB GPU. The shorter clip reduces the token count by 29.4%. This measures the input workload. The native measurements below cover the 39-frame case. The prior Docker planner used 16.33 MiB in an idle sample, excluding the Docker VM. The native one-shot worker exits after the job, releasing its process memory.

## Native setup verified on November 29, 2026

The Windows installer at VideoTurko revision `79c024fc076ac1babee8a9277052515809e501d6` selected `stock_cuda12` for Ampere. The installed sd-cli.exe has SHA-256 `add0215fec1e081d81c212617aa32735cc5f19d9a593223109784cd309ad6d46`. Its device listing loaded the CUDA backend and identified the RTX 3050 Ti Laptop GPU as CUDA0 with compute capability 8.6. Native ffprobe 9.0.2 and the worker's media check accepted a synthetic 39-frame AVI with audio and rejected a 38-frame AVI for the same request.

With that engine selected, the native wrapper planned 39, 56, 141 and 209 frames at 2,880, 4,080, 10,080 and 14,880 tokens respectively. All four plans selected one stage and f32. The stock engine lacks the patched latent handoff used by the Linux profile. These dry runs preceded weight installation.

## Accepted native baseline on November 29, 2026

Three fresh Windows worker processes rendered `A sailboat crosses a calm lake.` at seed 42, 640x384, 39 frames, 24 fps, six steps and f32. The laptop was on AC power using the Balanced Windows power plan, NVIDIA driver 617.14 and the stock engine identified above. Each of the four files in the pinned model manifest passed SHA-256 verification. The first launch followed installation and hashing. The degree of filesystem cache warming was uncontrolled. The Docker compiler was paused throughout these measurements.

| Launch and job ID | Wrapper time | Diffusion | Video / audio decode | Peak GPU memory | Peak GPU temperature | Available host RAM, first sample / minimum |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| First `09b29b109489408980e79f035b144819` | 360.281 s | 285.88 s | 20.64 / 3.21 s | 3,089 MiB | 72 °C | 3,142 / 5 MiB |
| Warm 1 `8540f046e14140439f1068ea086af214` | 268.891 s | 203.26 s | 21.88 / 3.08 s | 3,111 MiB | 74 °C | 7,013 / 14 MiB |
| Warm 2 `3583870c4d92445ba29427a9743023ed` | 156.421 s | 83.89 s | 20.70 / 2.96 s | 3,111 MiB | 78 °C | 8,109 / 2 MiB |

The warm median was 212.656 s for 39 accepted frames. Individual throughput was 0.108, 0.145 and 0.249 frames per wall-clock second. Wrapper time includes its gate. The additional orchestrator media check and queue wait are outside that interval. Separate full model-load and validation times were unavailable. GPU samples were requested every 500 ms.

All three AVI files had SHA-256 `72c221a95fb8b43a57261c4fd369826bd3941ddc5e31365d75934df43910a108`. ffprobe decoded 39 frames and found audio in every run. The upstream gate measured noise 1.05 and mean flow 0.68. The contact sheet shows the sailboat throughout, including the final sampled frame. Logs and media are under `artifacts/<job-id>/` and the host/GPU traces under `artifacts/{first39,warm39a,warm39b}-<job-id>/`.

Peak sampled system RAM usage was 15.74, 15.73 and 15.74 GiB out of 15.75 GiB. Median system-wide page input was about 36,735, 34,160 and 22,350 pages/s, including file-backed reads from mapped weights. Page output occurred in 11/272, 12/206 and 8/120 host samples respectively. The first run's system pagefile usage grew from about 0.5 to 2 GiB. Available host memory varied considerably between runs. The timing spread cannot be attributed to cache alone. Under this memory pressure the largest verified native profile remains 39 frames. Larger profiles are dry-run plans.

## Docker runtime verification on November 29, 2026

The `worker-base` target uses the same CUDA 12.6.3 runtime, worker, pinned wrapper and media tools as the final renderer. To reproduce this stage from a prepared checkout, run `docker build --target worker-base -f deploy/Dockerfile.cuda -t localvideoorch-worker-base:local .`. The final `runtime` target adds the patched engine.

On this laptop, a container started with `--gpus device=0` allocated 4 KiB through the CUDA runtime, filled it on the GPU and verified all bytes after copying them back. An isolated queue and one-shot worker planned the 39-frame, seed-42 request. The media checker decoded a synthetic 39-frame AVI at 640x384 with audio. The upstream OpenCV script reported 39 frames, noise 0.61 and mean flow 0.78. These checks exercised GPU access, planning and media validation. The full-image experiment below uses the compiled engine and real weights.

The Docker build context contained the pinned patch set and passed its SHA-256 manifest check. The installed Windows engine and local job artifacts were excluded. Free physical memory on Windows dropped to about 1 GiB during the runtime build. The subsequent SM 86 build ran one compilation job at a time and completed all 459 build steps.

## Accepted Docker render on November 30, 2026

The final CUDA 12.6.3 image built the complete pinned patch series for SM 86. The installed sd-cli passed its embedded SHA-256 check (`aa402b72d09ae8b19ab3642f7514a886db1cb64bcfdf0affa8c7e7d9520cc512`) and enumerated CUDA0 in the final container. The local image index was `sha256:b062ce87f3d863168e046fb8152d1f69f60ef4456170259773038494fedc69f4`. The Windows model directory was bind-mounted read-only in Docker Desktop.

The one-shot GPU worker completed job `fe181ab1a0d8477dac4017034d67c063` using the native baseline prompt, 39 frames, seed 42 and one stage. Wrapper time was 1,404.671 s (0.028 accepted frames/s), including 1,180.74 s for sampling, 92.68 s for video decode and 7.83 s for audio decode. The upstream gate measured noise 1.10 and mean flow 0.74. The independent ffprobe check decoded 39 frames at 640x384 and found audio. The output AVI had SHA-256 `ac1f9eaeb48d10dc3ac293c90d4b4fbf952e5b43fc878941844b9470897258e5`. Separate decoded video and audio hashes both differed from the native stock engine's output.

A trace started after job launch collected 294 samples roughly five seconds apart. The observed maxima were 3,053 MiB of GPU memory and 59 °C. Windows available physical RAM reached 191 MiB and VM free swap reached 1,586 MiB of 2,048 MiB. The Docker VM had 7.63 GiB RAM. This single run establishes that the container can render the baseline. Differences in engine revision, cache state and file access prevent attributing the timing difference to Docker alone. Native Windows remains the measured faster deployment for this laptop.
