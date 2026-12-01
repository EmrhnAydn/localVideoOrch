# Development plan for Laptop Lite

The first release target is a reproducible 39-frame, 640x384 clip that passes the video and audio checks on the 16 GB Windows laptop with its 4 GiB RTX 3050 Ti. Use native Windows for the first measurements. Keep Docker as the second deployment target.

| Milestone | Status | Completion evidence |
| --- | --- | --- |
| 1. Lightweight orchestration | Delivered | A native one-shot worker and Docker planner consume durable jobs and exit. A 39-frame smoke plan succeeds with the pinned upstream wrapper. |
| 2. Model inventory | Delivered | The native worker and inventory command resolve the same model folder. A quick scan checks file sizes. Optional streaming SHA-256 detects same-length corruption. |
| 3. First accepted native clip | Delivered | Three independent one-shot jobs produced the same 39-frame AVI with audio. All three passed the upstream quality gate and the decoded-frame check. |
| 4. Measure and tune | Baseline measured | First launch took 360.281 s. The two warm repeats took 268.891 and 156.421 s. Starting host memory and cache residency varied. Sampling dominated inference time. Keep the measured stock profile. |
| 5. Establish the supported range | All eleven native frame choices verified with the patched engine | The native frame-grid tests produced accepted clips from 39 to 209 frames. The earlier stock runs reached 2–14 MiB of available host memory. Keep capacity limits specific to the backend and host. |
| 6. Verify the GPU container | Delivered | The patched SM 86 engine built and completed the same 39-frame, seed-42 job in 1,404.671 s. The upstream gate and independent audio/video checks passed. Both decoded streams differed from the Windows stock output. |

All four weights were downloaded and verified against the pinned SHA-256 manifest on November 29, 2026. They occupy 31,473,112,040 bytes on SSD. Job IDs, stage timings, memory traces and the accepted output hash are described in the [benchmark record](benchmark.md).

## Private Studio release plan

The first shared product targets invited members on one managed host. The current delivery includes owner-scoped workspaces, account revocation, a worker broker, member-facing plan-only mode, a local readiness command, and automated planner checks on Windows and Linux. A successful readiness probe confirms that Studio can serve a session request, read the required database schemas and authenticate to its broker. A completed plan also verifies worker execution.

| Release decision | Remaining work | Evidence required |
| --- | --- | --- |
| Admit pilot members | Configure the organization's provider, trusted HTTPS and separate service identities, then run the pilot acceptance checks. | Two invited members complete the [pilot acceptance checks](private-studio.md#private-pilot-acceptance). The HTTPS probe passes on a member workstation and the Windows ACL probe confirms denial under an unrelated host account. |
| Enable shared rendering | Measure temporary artifact usage, available host RAM and GPU memory independently on the deployed backend. Set the disk peak and reserve. | A 39-frame job passes the quality gate, plays in the browser, and releases storage after deletion. Existing native benchmark results support profile selection. |
| Recover from host loss | Restore an encrypted snapshot of identity, queue and artifacts on an isolated host. Reapply suspensions and deletions, invalidate credentials and time the recovery. | Restored members see only their own retained work. Previous tokens are refused. The operator records recovery time and the age of recovered data. |
| Distribute repeatable upgrades | Use the [versioned bundle and CI rehearsal](product-release.md). Rehearse on the target deployment with encrypted snapshots and retained images. | CI checks a clean install, upgrade and matched-data rollback. A second operator repeats the procedure on the deployment host. |
| Support ongoing operation | Assign ownership of certificate renewal, provider offboarding, disk pressure and worker outages. Connect readiness and a worker completion check to the site's monitoring. | A staged outage raises an actionable alert and the operator verifies recovery with a completed plan. |

The automated recovery drill covers a matched synthetic snapshot, credential revocation, suspension replay, deletion replay and artifact cleanup. The host-loss release gate requires the encrypted restore rehearsal on the deployment host. [Recovery procedure](private-studio.md#import-restore-and-release-checks)

The authenticated planner probe detects a stopped worker even when Studio readiness succeeds. CI verifies the outage and recovery with the actual worker. Connect the probe to site monitoring and verify alert delivery during the deployment rehearsal. [Planner completion check](product-deployment.md#check-planner-completion)
