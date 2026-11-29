---
name: engine-integration
description: Integrate a VideoTurko revision or Linux CUDA engine into the local worker and its Docker image.
---

Read docs/upstream-review.md and check the pinned scripts/uret.sh arguments, model paths and gate exits. Keep the native executable outside the CPU control image. Exercise a plan using the actual upstream wrapper. Check for a gated AVI before marking a render successful. Record engine, patch and model identities when changing the native build.
