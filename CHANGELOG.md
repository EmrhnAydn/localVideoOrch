# Changelog

## v0.1.0 — 2026-12-02

First public source release of Frame Studio (Local Video Orchestrator).

- Plan a text-to-video job from the Windows browser workspace or CLI before downloading model weights.
- Run a native or Docker GPU worker with persistent job history, per-job logs, quality checks and media downloads.
- Deploy the private Docker planner with HTTPS, OIDC sign-in and invitation-based member access.
- Verify the source ZIP and dependency manifest with the supplied SHA-256 checksums. The operator guide covers installation, upgrade and rollback.

The reference GPU is the RTX 3050 Ti Laptop GPU with 4 GiB of VRAM. Rendering requires a separately installed engine and model set. [Setup](docs/local-setup.md) · [Benchmark results](docs/benchmark.md) · [Release guide](docs/product-release.md)
