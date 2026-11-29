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

For each run retain job ID, exact input, cold/warm designation, elapsed seconds, accepted frames per elapsed second, peak sampled VRAM, peak RAM, paging behavior, temperatures, gate verdict and output path. A 500 ms trace can miss short allocation peaks. Report a failed run with its stage and log. Repeated allocation failures, thermal throttling or paging call for a shorter profile or a host-memory experiment before further tuning.

## Laptop Lite planning comparison

The pinned Windows wrapper planned 39 frames as 2,880 tokens and 56 frames as 4,080 tokens. Both used 640x384, seed 42, the same sailboat prompt, a single stage and f32 compute on the detected 4,096 MiB GPU. The shorter clip reduces the token count by 29.4%. This measures the input workload. Wall time, peak host memory, peak VRAM and quality still need a real render. The prior Docker planner used 16.33 MiB in an idle sample, excluding the Docker VM. The native one-shot worker exits after the job, releasing its process memory.
