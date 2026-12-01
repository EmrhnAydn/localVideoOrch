# Local Video Orchestrator

Write code, instructions and benchmark records in English. Start with README.md and docs/architecture.md. The target is one RTX 3050 Ti Laptop GPU. Treat storage, GPU memory and host memory as separate budgets.

The control CLI and worker share a durable job protocol. Change the domain before changing a profile in an adapter. Keep dependencies pointing from services and adapters toward core. Apply the nearest AGENTS.md when working in a component.

Use the project skills in .agents/skills for job lifecycle changes, engine integration and performance experiments. Run the checks in README.md after changing their respective paths.

## Git checkpoints

Before development, inspect the working tree and the configured branch and remotes. When resuming with unpublished project changes, review the files, commit the existing project state as a baseline, and push it to the project's `origin` before editing. A clean, published HEAD already serves as the baseline.

After each coherent improvement, run its checks, review the staged diff, commit with a descriptive English message, and push the working branch to `origin`. Verify the remote commit and report any failed checks or push. Keep credentials, local databases, model weights, and private job artifacts out of commits. Preserve unrelated work and use ordinary fast-forward pushes.
