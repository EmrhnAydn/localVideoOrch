# Frame Studio

Frame Studio is an open-source, self-hosted workspace for planning and rendering short videos from text prompts. Submit a prompt in the browser or from PowerShell, follow its progress, and play or download the result. A SQLite queue keeps jobs on disk between sessions. The worker runs the pinned VideoTurko engine on your machine.

[Download v0.1.0](https://github.com/EmrhnAydn/localVideoOrch/releases/tag/v0.1.0) · [Release notes](CHANGELOG.md) · [Installation and rollback](docs/product-release.md)

## Watch a result

> A sailboat crosses a calm lake.

[![Animated preview of the generated sailboat crossing the lake](docs/sailboat-preview.gif)](services/studio/sailboat.mp4)

[Watch the full-resolution MP4](services/studio/sailboat.mp4) · 640 × 384 · 39 frames · 24 fps · 1.625 seconds

This clip came from the native Windows worker and plays on the Studio welcome screen. You can try the same scene by opening **More options** in the prompt toolbar and inserting the sample prompt.

## Try your first plan on Windows

Install Git and Python 3.10 or later. Open PowerShell in the extracted source directory or a clone of this repository. Planning needs no GPU or model download.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe tools/prepare.py
.\.venv\Scripts\python.exe -m services.web
```

Open [Frame Studio on localhost](http://localhost:8765), choose **Plan only**, enter a scene such as “A red train crosses a stone bridge,” and submit. When the job shows **Planned**, open its worker log to inspect the engine settings. Press Ctrl+C in PowerShell to stop Studio. Your local history is available the next time you start it.

## Render on a laptop

The native Windows worker produced a 39-frame clip with audio at 640 × 384 and 24 fps in six minutes on the reference laptop. The Docker GPU worker completed the same profile in 23 minutes 25 seconds. Both passed the upstream quality gate. [Benchmark record](docs/benchmark.md)

| Resource | Reference setup |
| --- | --- |
| GPU memory | NVIDIA RTX 3050 Ti Laptop GPU with 4 GiB VRAM, one render at a time |
| Host memory | 16 GB RAM on the Windows laptop |
| Storage | 29.31 GiB on SSD for the four model files, plus space for the engine, temporary files and outputs |

Follow the native setup guide to install the engine, obtain and verify the weights, and run a first render. Install FFmpeg for in-browser playback. [Windows and Docker instructions](docs/local-setup.md) · [Model terms](docs/LISANS_UYARISI.md)

### Make your first clip

1. After setting up the engine and weights, open Studio and choose **Render video**. Insert the sailboat prompt, select **39 frames**, and set the seed to **42** under **More options** to match the reference run.
2. Press the **↑** button. Open the chat in the sidebar to follow the worker’s progress while the GPU renders your scene.
3. When the job shows **Completed**, play the browser preview or download the original AVI. Try a second prompt in the same chat, such as “A sailboat crosses a calm lake at sunset.” Keep the seed and frame count fixed to compare the scenes.

Use **New chat** for a different project and **Search chats** to find an earlier prompt. **Share to chat** adds a finished video to another conversation without spending GPU time rendering it again.

### Understand your job’s status

| Status | What you can do |
| --- | --- |
| Queued | The request is saved and waiting for a worker in its mode. You can still cancel it. |
| Running | Open the job to follow engine progress. The laptop renders one job at a time. |
| Planned | Inspect the proposed settings in the worker log. Submit the prompt in **Render video** mode when you want a clip. |
| Completed | Play the preview or download the AVI. If only the download works, check that FFmpeg is on Studio’s PATH. |
| Failed | Open the worker log for details. If the quality gate rejected a readable clip, a review preview may also be available. |
| Cancelled | The request stays in history. Submit the prompt again to create a fresh job. |

## Plan from PowerShell

To try a terminal-only session, stop Studio and open PowerShell in the prepared repository directory. With an empty plan queue, these commands submit the sailboat scene, process it, and show the resulting engine settings.

```powershell
$python = ".\.venv\Scripts\python.exe"
$job = (& $python -m services.control submit "A sailboat crosses a calm lake." | ConvertFrom-Json).id
& $python -m services.worker --once
& $python -m services.control status $job
Get-Content "artifacts/$job/worker.log"
```

The one-shot worker processes the oldest queued plan and exits. The browser and CLI share the local queue, so you can reopen Studio to find the submission in your history. [More CLI and worker examples](docs/local-setup.md#laptop-lite-on-windows)

## Run a shared installation

The quick start opens a single-user Studio on loopback. For invited users, Private Studio adds HTTPS, OIDC sign-in, separate member workspaces and authenticated CLI access. The v0.1.0 source package targets the Docker planner. GPU deployments require validation on the target host. [Private Studio deployment](docs/product-deployment.md) · [Operator acceptance checks](docs/private-studio.md)

## Develop and contribute

The control CLI and browser share a durable job protocol. Workers claim jobs and call the engine independently. For a change, describe the behavior, run the applicable checks, and include the results in your pull request. [Architecture](docs/architecture.md) · [Local checks](docs/local-setup.md#checks) · [Security reporting](SECURITY.md)

## License and credits

Frame Studio builds on [VideoTurko](https://github.com/alexturkey/VideoTurko). The repository source is MIT-licensed. Model weights are downloaded separately and carry their own terms, including conditions on generated outputs. [MIT license](LICENSE) · [Upstream notices](NOTICE) · [Third-party components](THIRD_PARTY.md)
