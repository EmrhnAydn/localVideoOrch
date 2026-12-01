# Local Video Orchestrator

This public fork of [VideoTurko](https://github.com/alexturkey/VideoTurko) adds a lightweight job queue, native Windows worker, and Docker services for laptops with 16 GB of RAM and 4 GB of VRAM. On an RTX 3050 Ti Laptop GPU, the native worker generated a 39-frame, 640×384 video with audio in six minutes and passed the upstream quality gate. The patched Docker GPU worker passed the same 39-frame render in 23 minutes 25 seconds. See the [benchmark record](docs/benchmark.md) for inputs and memory measurements.

The control CLI submits jobs to SQLite. A separate worker invokes the pinned VideoTurko wrapper for planning or rendering. Run `tools/prepare.py` to fetch the original scripts and patches under `vendor/VideoTurko/`. The upstream command-line tools and translations are available in that checkout.

Read the [engineering review](docs/upstream-review.md) for bottlenecks and machine observations, the [architecture](docs/architecture.md) for directory ownership and lifecycle, and the [benchmark protocol](docs/benchmark.md) for the first real GPU runs.

## Browser studio

For a shared local installation, use Private Studio. Review the findings and deployment checks in the [local security assessment](docs/product-security.md#local-deployment-assessment-2026-12-02).

For private workspaces with sign-in, member invitations, account settings and authenticated CLI access, follow the [private Studio deployment guide](docs/private-studio.md). The local startup below opens the offline, single-user Studio.

For a versioned Docker planner installation, use the [Private Studio release guide](docs/product-release.md).

After the native environment setup below, start the studio from the project root:

```powershell
.\.venv\Scripts\python.exe -m services.web
```

Open [Frame Studio](http://localhost:8765). In the prompt toolbar, choose **Render video** to generate a clip or **Plan only** to inspect the proposed engine settings. The frame picker shows the estimated clip length at 24 fps. Use **More options** to set the seed or insert the sample prompt, then use the up arrow to submit. Results appear below the prompt. Each submission goes into the matching queue. On Windows the studio starts a one-shot worker for pending work, including jobs waiting when it opens. The worker releases the model and exits after each job. Pass `--external-workers` to manage workers separately. Docker uses the worker service.

Choose **New chat** and submit a prompt to save a conversation. Later submissions stay in that chat. Open its entry in the sidebar to follow engine progress and play its results. **Search chats** searches all prompts. **Share to chat** adds a video to another conversation without queuing another render. Older submissions appear as individual chats. Completed clips with browser previews have playback controls and an original AVI download. When an otherwise readable render fails the quality gate, a separately labeled review preview can be inspected on its failed job. Select **Frame Studio** to return to the sailboat welcome screen.

Browser playback uses FFmpeg on the studio's PATH. The Docker studio includes it. The studio converts a job's original video and audio to an MP4 on first access and caches it in the state directory under `previews/`.

The studio refreshes the selected conversation every three seconds. Filter active or finished jobs, cancel a queued job, inspect worker logs, or download a completed AVI for playback. The playground opens with a muted loop of the verified native sailboat render. Pause the sample or reuse its scene prompt in the workspace. The sample starts paused when reduced motion is enabled.

For a Docker planner, run `docker compose up -d --build studio worker` after preparing the upstream checkout. For the Docker renderer, set `MODEL_DIR` as described below and use both Compose files when starting those services. The studio uses its deployment's queue and artifact directory. Compose publishes the single-user interface on loopback.

## Laptop Lite on Windows

Track delivered work and remaining experiments in the [development plan](docs/development-plan.md).

Inspect the native worker's model directory with `.\.venv\Scripts\python.exe -m services.models`. Add `--verify` to compare file contents against the pinned SHA-256 hashes. Both modes are read-only. The command emits JSON and exits with 0 when the requested checks pass, 1 for missing or mismatched weights, and 2 for an unreadable or invalid manifest.

Use the native one-shot worker on the 16 GB laptop. It runs the pinned Windows wrapper directly and exits after processing one job. Windows can use the available host memory without starting the Docker Linux VM. The default clip is 39 frames at 24 fps (1.625 seconds), 640x384, seed 42. This is the shortest clip in the project's supported range. Specify `--frames 56` for the previous default. Previously queued jobs keep their original frame counts.

After preparing the Python environment and pinned upstream checkout as described below, run these commands from the project root.

```powershell
$python = ".\.venv\Scripts\python.exe"
$job = (& $python -m services.control submit "A sailboat crosses a calm lake." | ConvertFrom-Json).id
& $python -m services.worker --once
& $python -m services.control status $job
Get-Content "artifacts/$job/worker.log"
```

On a fresh checkout, create the environment with `py -3 -m venv .venv`, run `.\.venv\Scripts\python.exe tools/prepare.py`, then install the pinned gate packages with `.\.venv\Scripts\python.exe -m pip install --no-cache-dir --require-hashes -r vendor/VideoTurko/scripts/kapi-gereksinim-windows.txt`. Planning only requires Python 3.10+ and the upstream scripts.

To install or upgrade the native engine on the 4 GiB RTX 3050 Ti Laptop GPU, run this after preparing the upstream checkout.

```powershell
.\.venv\Scripts\python.exe tools/install_ampere_engine.py
```

The installer pairs VideoTurko's v0.1.4 patched video engine with the Windows CUDA backend from its matching stable-diffusion.cpp revision. It verifies the downloads, checks that the engine can see CUDA0, and saves the selection for the studio and CLI. It reuses your installed models. On this laptop the worker uses one stage at 39 frames. For 56 through 209 frames it runs diffusion and decoding in separate processes, groups attention heads, and splits the video decoder's work to fit the 4 GiB card.

An existing Windows VideoTurko installation also works. Set `VT_ROOT` to its installation directory so the wrapper can read the installed engine selection, and `VT_MODEL_DIR` to the folder with the verified model files. Provide ffprobe on PATH or beside sd-cli.exe. The upstream gate uses the installation's Python environment if present, or the worker's Python executable. `VT_PYTHON` explicitly selects a gate interpreter. Submit with `--mode render`, then run `& $python -m services.worker --mode render --once`. Check the submitted job's status for the accepted AVI or failure detail. Each invocation processes the oldest queued job of the chosen mode. An empty queue exits immediately.

Native jobs use .state/ for SQLite and locks. Docker uses its own named volume. Run one render backend at a time on the physical GPU. Both backends share the same job model, preserve the upstream quality gate and write per-job artifacts. The four model files still require 29.31 GiB of SSD storage. Shortening the clip reduces temporal work while retaining the same model weights.

### Find, wait for, or cancel a job

For a first native render after installation, use the following commands in PowerShell. The one-shot worker processes the oldest queued render, so start this example with an empty render queue.

```powershell
$python = ".\.venv\Scripts\python.exe"
$job = (& $python -m services.control submit "A sailboat crosses a calm lake." --mode render | ConvertFrom-Json).id
if ($LASTEXITCODE -ne 0) { throw "Render submission failed" }
& $python -m services.worker --mode render --once
$result = & $python -m services.control wait $job --timeout 0 | ConvertFrom-Json
if ($result.status -eq "completed") { Invoke-Item -LiteralPath $result.detail } else { $result }
```

Run these commands in the same environment used for submission. For Docker jobs, replace `& $python -m services.control` with `docker compose run --rm control`.

```powershell
& $python -m services.control list --limit 10
& $python -m services.control wait $job --timeout 600
& $python -m services.control cancel $job
```

`list` returns recent submissions newest first, including prompts and IDs. Use `wait` while a worker is processing the queue. It prints the final record and exits with 0 for planned or completed, 1 for failed, cancelled or unknown, and 2 if the timeout expires. Omit the timeout to wait indefinitely. A timeout leaves the job in the queue or with its worker. Use `cancel` while a job is queued. Its response shows the resulting status, and exit code 1 means the job was missing or had already started or finished.

## Docker planner

Use Linux containers in Docker Desktop. On a fresh clone, fetch the pinned dependency with Git and Python 3.10+ first.

```powershell
python tools/prepare.py
```

With the checkout prepared, the remaining commands need only Docker and PowerShell.

```powershell
docker compose --profile cli build
docker compose up -d worker
$job = (docker compose run --rm control submit "A red train crosses a stone bridge." | ConvertFrom-Json).id
docker compose run --rm control status $job
Get-Content "artifacts/$job/worker.log"
```

Status moves from queued to running to planned. Run status again if the worker is still processing. The log contains the exact engine arguments and stage settings. Worker messages emitted by the pinned upstream scripts retain their original language. For on-demand Docker operation, omit the persistent worker startup and run `docker compose run --rm worker --once` after submitting the job.

## GPU rendering

The four external model files total 29.31 GiB. Review the [upstream model license information](https://github.com/alexturkey/VideoTurko/blob/79c024fc076ac1babee8a9277052515809e501d6/docs/LISANS_UYARISI.md) before obtaining or using the weights. On a fresh Windows installation, run `powershell.exe -NoProfile -ExecutionPolicy Bypass -File vendor/VideoTurko/scripts/kur.ps1 -Adim model` and follow its license prompt. The example below mounts the resulting native model directory read-only into Docker. If your verified weights are elsewhere, set `MODEL_DIR` to that folder instead.

```powershell
$env:MODEL_DIR = (Resolve-Path vendor/VideoTurko/model).Path
docker compose -f compose.yaml -f compose.gpu.yaml up -d --build worker
$job = (docker compose run --rm control submit "A sailboat crosses a calm lake." --mode render --frames 39 | ConvertFrom-Json).id
docker compose run --rm control status $job
```

The override switches the worker to render jobs and exposes GPU 0. Plan submissions stay queued until a plan worker returns. The first native image build downloads the CUDA toolchain and compiles the patched engine with one build job to limit peak RAM. Keep weights on SSD. This host's Docker VM reported 7.63 GiB RAM. Check available host and VM memory before a render since upstream reports about 10–11 GB during generation.

The output for a completed job is under artifacts/<job-id>/runs/. Its status includes the container path. Failed jobs retain worker.log and any intermediate files. Inspect them before resubmission. To switch back, run `docker compose up -d --build worker`. To stop the stack, run `docker compose down`. Job state persists in the named volume.

## Checks

On Windows, after preparing the pinned source, run `.\.venv\Scripts\python.exe tools/check_native_plan.py`. This submits a sample prompt to a temporary queue, launches the native plan worker, checks the persisted result and removes the temporary workspace. It returns JSON and a nonzero exit code on failure. GitHub Actions runs this acceptance check and the unit suite on Windows.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
docker compose --profile cli config --quiet
docker compose -f compose.yaml -f compose.gpu.yaml config --quiet
```

Use the planner example for a smoke test across the real service boundary. To exercise a two-stage Docker plan, add `--frames 209` to submit. The patched Windows engine also plans two stages at this length. A successful real render additionally requires the audio/video checks and the upstream quality gate.
