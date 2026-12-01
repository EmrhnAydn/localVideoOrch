from dataclasses import dataclass


DEFAULT_FRAMES = 39
LAPTOP_SINGLE_STAGE_MAX_FRAMES = 39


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
    claim_token: str | None = None
