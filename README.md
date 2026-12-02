# Frame Studio

Frame Studio is an open-source, self-hosted workspace for planning and rendering short videos from text prompts. Submit a prompt in the browser or from PowerShell, follow its progress, and play or download the result. A SQLite queue keeps jobs on disk between sessions. The worker runs the pinned VideoTurko engine on your machine.

[Download v0.1.0](https://github.com/EmrhnAydn/localVideoOrch/releases/tag/v0.1.0) · [Release notes](CHANGELOG.md) · [Installation and rollback](docs/product-release.md)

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

## Run a shared installation

The quick start opens a single-user Studio on loopback. For invited users, Private Studio adds HTTPS, OIDC sign-in, separate member workspaces and authenticated CLI access. The v0.1.0 source package targets the Docker planner. GPU deployments require validation on the target host. [Private Studio deployment](docs/product-deployment.md) · [Operator acceptance checks](docs/private-studio.md)

## Develop and contribute

The control CLI and browser share a durable job protocol. Workers claim jobs and call the engine independently. For a change, describe the behavior, run the applicable checks, and include the results in your pull request. [Architecture](docs/architecture.md) · [Local checks](docs/local-setup.md#checks) · [Security reporting](SECURITY.md)

## License and credits

Frame Studio builds on [VideoTurko](https://github.com/alexturkey/VideoTurko). The repository source is MIT-licensed. Model weights are downloaded separately and carry their own terms, including conditions on generated outputs. [MIT license](LICENSE) · [Upstream notices](NOTICE) · [Third-party components](THIRD_PARTY.md)
