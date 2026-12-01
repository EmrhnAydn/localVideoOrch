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

## Native 209-frame memory investigation on November 30, 2026

The reported 640×384, seed-42 job `c3042fc3088b41b1a187464ca440fa68` failed during the first diffusion block. At that point the stock CUDA engine requested 5,127 MB of device memory and reported 2,959 MB available. The wrapper's tiling diagnostic also matches diffusion allocation errors. This job never reached the VAE.

At upstream revision `79c024fc076ac1babee8a9277052515809e501d6`, the two-stage v0.1.0 Windows release (`sd-cli.exe` SHA-256 `c5cebe7888b55694dc8227b6a33844dbc2405ccc196cae38b5d41ca6dfcdb4cf`) still failed during diffusion. Job `8811c1e2a920463f88bcc196a7c69bfe` needed a 2,512 MB workspace and had 2,218 MB available. With the v0.1.4 speed pack, grouped attention at the default 0.05 GiB attention budget and 64 MiB chunks hit a CUDA allocation error (`0017fd99e00c46bb9cb3864f49338a79`). An experiment at 0.01 GiB and 16 MiB exceeded the graph node limit (`96bec77c3bc64985b243544457cd0998`).

The next profile used a 0.025 GiB attention budget, 48 MiB chunks, host storage for eligible diffusion cut tensors of 1 MiB or larger and two extra graph cuts per video decoder block. The v0.1.4 executable SHA-256 was `c21ad8c2686b01d433349bb19dcd87d965a74ec38caf55b451b3093c112b4c3b`. The worker reused the installed four model files. Before the repair, the host reported about 6.8 GiB of available physical memory, 369.5 GiB of free storage and 4,096 MiB of total dedicated GPU memory. Real Windows dry runs covered all eleven frame options from 39 through 209.

Job `f9bdd8ee5def4f25965f0171f049a98f` completed its first diffusion step in 1,163.41 s with the speed pack's original CUDA backend. Windows reported about 0.96 GiB of shared GPU memory during that step. The run was stopped during the second step because the projected runtime exceeded the wrapper deadline. A 3 GiB device budget with buffer reuse disabled failed in CUDA allocation in job `ab6fcc12c1b14624bade62edb6f1ab59`.

### Native Ampere backend on December 1, 2026

The installer keeps VideoTurko's v0.1.4 CLI, patched diffusion library, CPU backend and CUDA 12.8 runtime. It installs `ggml-cuda.dll` from the Windows CUDA 12 release for stable-diffusion.cpp commit `32d516c0197ed5ca31305b8575e14eb1451fad33`, which pins ggml commit `d803c238f67915fb825a9aa4df27b99356d51597`. The DLL SHA-256 is `26254d282942dc0c59546a6a083db430405a8b2ca8b9905624333df8eb2de843`. This replaces the release's Pascal CUDA kernels with the upstream CUDA backend. The four model files and the original quality gate are common to both installations.

With this backend, job `27b6a3028ff54424a6cb9b3983db0482` reached diffusion segment 50 of 52 before its configured 3 GiB budget came up 9.91 MiB short. The card still reported 371.70 MiB free. At a 3.5 GiB budget, job `d29004232cc140fdb3af6c01712ab6d2` completed the first diffusion step in 93.00 s on the same prompt, seed and frame count.

The retry completed in 755.625 s. The wrapper measured 619 s through the first-stage latent handoff. The second-stage engine reported 94.31 s for generation including decode. The upstream gate accepted 209 frames with noise 0.93 and mean flow 2.18. The worker independently decoded exactly 209 frames at 640×384 and detected audio. Peak sampled dedicated GPU usage was 3,671 MiB of 4,096 MiB at five-second intervals. Cache state and peak host RAM for this run are unknown. The AVI and both stages' raw logs are under `artifacts/d29004232cc140fdb3af6c01712ab6d2/runs/native/`.

### Verification across the native frame picker

All eleven options produced a 640×384 AVI that passed the upstream quality gate. The worker independently decoded the requested number of frames and found an audio stream in each accepted clip. All runs used seed 42. The prompts varied, so the times below describe individual runs. The isolated validation jobs and their logs are under `artifacts/frame-grid-20261201/`. The original 209-frame retry is recorded above.

| Accepted frames | Scene | Wrapper seconds, in frame-count order |
| --- | --- | --- |
| 39, 56 | Sailboat | 166, 191 |
| 73, 90 | Horse and rider | 221, 260 |
| 107, 124 | Wolf | 391, 357 |
| 141, 158, 175, 192 | Moving toy car | 404, 464, 521, 572 |
| 209 | Original horse and rider prompt | 756 |

A 158-frame toy-car run at the 3.5 GiB engine budget failed during a CUDA device copy. The same prompt and seed passed at 3.25 GiB. The worker uses that tested budget for 158, 175 and 192 frames. The 209-frame profile retains the 3.5 GiB budget used by the accepted retry.

The gate also rejected separate sailboat and rider clips at 73 and 107 frames for noise and a wolf clip at 141 frames for insufficient motion. Each length passed with the next scene tested. The rejected runs and their diagnostics remain in the validation directory.
