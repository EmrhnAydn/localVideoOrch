---
name: gpu-benchmark
description: Compare MiniMax H3 inference profiles on the 4 GiB RTX 3050 Ti Laptop GPU.
---

Follow docs/benchmark.md. Pair runs by prompt, seed, engine revision and frame count. Compare accepted outputs and separate cold startup from warmed filesystem cache. Record available host memory and VRAM before launch. Stop increasing frames after an allocation failure, quality rejection or sustained paging. Preserve the failing log and the last accepted profile.
