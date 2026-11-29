"""Application ports and execution policy for one queued job."""
from typing import Protocol

from core.domain import DEFAULT_FRAMES, Job, Request

# Preserve the original import surface for clients of the first public release.
__all__ = ["DEFAULT_FRAMES", "Job", "Request", "Engine", "Queue", "process_next"]


class Queue(Protocol):
    def claim(self, mode: str) -> Job | None: ...
    def finish(self, id: str, status: str, detail: str) -> None: ...


class Engine(Protocol):
    def run(self, job: Job, mode: str) -> str: ...


def process_next(queue: Queue, engine: Engine, mode: str) -> bool:
    job = queue.claim(mode)
    if job is None:
        return False
    try:
        detail = engine.run(job, mode)
    except Exception as error:
        queue.finish(job.id, "failed", str(error))
    else:
        queue.finish(job.id, "planned" if mode == "plan" else "completed", detail)
    return True
