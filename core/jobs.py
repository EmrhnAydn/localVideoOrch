from dataclasses import dataclass
from typing import Protocol


DEFAULT_FRAMES = 39


@dataclass(frozen=True)
class Request:
    prompt: str
    frames: int = DEFAULT_FRAMES
    seed: int = 42

    def __post_init__(self):
        if not self.prompt.strip() or len(self.prompt) > 4000:
            raise ValueError("Supply a prompt of 1 to 4000 characters")
        if self.frames not in range(39, 210, 17):
            raise ValueError("Use 39 to 209 frames in increments of 17")
        if not 0 <= self.seed <= 2147483647:
            raise ValueError("Seed must be a nonnegative signed 32-bit integer")


@dataclass(frozen=True)
class Job:
    id: str
    request: Request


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
