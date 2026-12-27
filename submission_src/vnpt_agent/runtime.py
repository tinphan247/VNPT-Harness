"""Apply the per-task deadline to commands in the task container."""
from __future__ import annotations

import asyncio
import math
import time

from harbor.environments.base import BaseEnvironment, ExecResult


class TaskEnvironment:
    def __init__(self, environment: BaseEnvironment, deadline: float, reserve_sec: float) -> None:
        self.environment = environment
        self.deadline = deadline
        self.reserve_sec = reserve_sec

    async def exec(self, command: str, *, timeout_sec: int, finalizing: bool = False) -> ExecResult:
        cutoff = self.deadline if finalizing else self.deadline - self.reserve_sec
        timeout = math.floor(min(timeout_sec, cutoff - time.monotonic()))
        if timeout < 1:
            raise TimeoutError("No time left to execute a task command")
        async with asyncio.timeout(timeout):
            return await self.environment.exec(command, timeout_sec=timeout)
