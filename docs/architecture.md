# Single-host architecture

```text
control CLI -> SQLite queue <- worker -> VideoTurko wrapper -> sd-cli (C++/CUDA)
                                 |             |
                                 |             +-> ffprobe and OpenCV quality gate
                                 +-> job-specific prompt, logs, latent and video
```

A command process submits work and exits. The native Windows Lite worker claims at most one queued job and exits when invoked with --once. The same worker supports persistent queue consumption in Docker. Windows uses a local SQLite database and a byte-range lock. Linux uses a local Docker volume and flock. Both processes can be started independently. The laptop profile needs no resident broker, server, model cache process or VM.

## Ownership and dependencies

| Directory | Responsibility |
| --- | --- |
| core/ | Request invariants, engine and queue interfaces, single-job execution policy |
| adapters/ | SQLite transactions, native process invocation and artifact checks |
| services/ | CLI composition and worker lifecycle |
| deploy/ | CPU control/planner image and multi-stage native CUDA build |
| tools/ | Reproduce the pinned source checkout |
| tests/ | Exercise lifecycle invariants with an isolated database and substitute engine |
| docs/ | Architecture, pinned source review and benchmark protocol |
| .agents/skills/ | Project-specific workflows for maintainers |
| vendor/VideoTurko/ | Generated, independently licensed upstream checkout |
| models/ | External weights mounted read-only in the render worker |
| artifacts/ | Persistent per-job outputs and diagnostic logs |

The domain imports only the standard library. The application depends on small queue and engine interfaces. Infrastructure implements those interfaces. Services assemble them. A second inference backend can implement the engine port while the queue and CLI retain their behavior.

## Job protocol

Submission creates an immutable request and job ID. A transaction changes the oldest eligible job from queued to running. An OS file lock in the shared state directory admits one worker per mode. A render occupies the GPU through decoding and quality validation. Only a successful wrapper exit with a nonempty AVI produces completed. A plan produces planned. Wrapper failures retain the upstream exit code and log path.

After worker loss, the next worker acquires the lock and marks abandoned jobs of its mode failed. Resubmission creates a fresh ID and output directory. Container shutdown terminates its process tree. Select one render backend and one state directory per physical GPU. Multiple independent Compose projects cannot coordinate through this lock.

## First release boundary

Text-to-video at 640x384 is the first vertical slice. The upstream worker owns frame scheduling, the optional latent handoff and validation. Adding image-to-video requires a typed input artifact, immutable image identity and the upstream frame limits. Network submission can later wrap the existing request and queue ports. A Rust control service is worth evaluating if queue or request processing becomes a measured bottleneck.
