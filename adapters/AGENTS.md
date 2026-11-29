# Persistence and inference adapters

Keep SQLite and the worker lock together in a local state directory. Windows Lite uses a byte-range lock and Linux uses flock. Hold the worker lock through claim, engine exit and terminal-state commit. Keep each job's prompt, logs and outputs in its own directory. Use subprocess argument arrays and preserve the upstream quality gate.
