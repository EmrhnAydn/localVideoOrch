# Single-host architecture

```text
control CLI -> SQLite queue <- worker -> VideoTurko wrapper -> sd-cli (C++/CUDA)
                                 |             |
                                 |             +-> ffprobe and OpenCV quality gate
                                 +-> job-specific prompt, logs, latent and video
```

A command process submits work and exits. The native Windows Lite worker claims at most one queued job and exits when invoked with --once. The same worker supports persistent queue consumption in Docker. Windows uses a local SQLite database and a byte-range lock. Linux uses a local Docker volume and flock. Both processes can be started independently. The laptop profile needs no resident broker, server, model cache process or VM.

## Clean Architecture review

Private Studio runs the HTTPS proxy, application service and worker under separate identities. Members use authenticated browser or CLI requests. The application owns identity and queue storage. Workers receive jobs over the authenticated local broker and write per-job artifacts. The Studio reads artifacts for delivery and removes expired outputs. The local readiness command checks the HTTP application, schemas and broker. The direct SQLite CLI and managed one-shot worker described below belong to the offline deployment. [Private deployment](product-deployment.md)

The browser calls the studio HTTP service. The studio writes validated requests through the same store as the CLI, and the independent worker consumes the queue. Each HTTP request gets its own short-lived database connection. The browser has no database or engine access. The studio uses a read-only artifact mount in Compose to deliver per-job logs and completed media. Its static client and API share one origin so the laptop needs only the studio and worker processes.

Follow one job from submission to completion. The control CLI constructs a validated Request and saves it. The worker selects a concrete queue and engine. The process_next use case claims the job, calls the engine and records the outcome through two small interfaces. This keeps GPU flags, subprocesses and SQLite transactions outside the execution policy.

| Boundary | Code | What may change independently |
| --- | --- | --- |
| Domain | core/domain.py | Prompt, seed and frame constraints |
| Application | core/jobs.py | Claiming work and recording a planned, completed or failed result |
| Infrastructure | adapters/store.py, adapters/videoturko.py, adapters/model_inventory.py | Persistence, native wrapper invocation, model discovery and verification |
| Entry points | services/control.py, services/worker.py, services/models.py | CLI syntax, process lifecycle and concrete dependency selection |

The CLI and worker share a SQLite schema and local state directory. This suits a single-host deployment. Moving workers to another machine would require a new queue implementation and artifact transport. The current plan and render processes stay independent of a network broker.

The tracked tree contains the orchestrator and its deployment recipes. The pinned vendor checkout supplies upstream scripts, patches and model manifests to both backends. Retained upstream notices and model-license documentation are part of the distribution.

## Directory ownership

| Directory | Responsibility |
| --- | --- |
| deploy/ | CPU control/planner image and multi-stage native CUDA build |
| tools/ | Reproduce the pinned source checkout |
| tests/ | Exercise lifecycle invariants with an isolated database and substitute engine |
| docs/ | Architecture, pinned source review and benchmark protocol |
| .agents/skills/ | Project-specific workflows for maintainers |
| vendor/VideoTurko/ | Generated, independently licensed upstream checkout |
| models/ | External weights mounted read-only in the render worker |
| artifacts/ | Persistent per-job outputs and diagnostic logs |

An additional inference backend can implement the engine port and be selected at worker startup.

## Job protocol

Submission creates an immutable request and job ID. A transaction changes the oldest eligible job from queued to running. An OS file lock in the shared state directory admits one worker per mode. A render occupies the GPU through decoding and quality validation. After a successful wrapper exit, the worker checks the nonempty AVI with ffprobe. Completion requires a 640x384 video stream with the requested number of decoded frames and an audio stream. The job directory retains media-check.json with the observed streams and verdict. A plan produces planned. Wrapper failures retain the upstream exit code and log path.

The control CLI can cancel a queued submission. Cancellation and claim both condition their writes on queued status, so a worker that has claimed a job keeps ownership. Cancelled jobs remain visible in history. After worker loss, the next worker acquires the lock and marks abandoned jobs of its mode failed. Resubmission creates a fresh ID and output directory. Container shutdown terminates its process tree. Select one render backend and one state directory per physical GPU. Multiple independent Compose projects cannot coordinate through this lock.

## First release boundary

Text-to-video at 640x384 is the first vertical slice. The native adapter selects the installed engine and requests two-stage generation for longer clips on the Ampere laptop profile. The upstream wrapper schedules both stages, transfers the latent and validates the result. Adding image-to-video requires a typed input artifact, immutable image identity and the upstream frame limits. Network submission can later wrap the existing request and queue ports. A Rust control service is worth evaluating if queue or request processing becomes a measured bottleneck.
