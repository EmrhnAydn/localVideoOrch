---
name: job-lifecycle
description: Change submission, job persistence, worker claims or recovery in Local Video Orchestrator.
---

Trace a submission from services/control.py through core and adapters/store.py to services/worker.py. Preserve atomic claims and terminal states. An interrupted render can leave partial artifacts. Recover under the exclusive worker lock and require a fresh job ID for a retry. Exercise empty queue, invalid input, engine failure and restart before accepting lifecycle changes.
