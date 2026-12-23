"""Send from this process, as asyncio background tasks.

For local use and hosts that keep the process running. Delayed triggers live in
memory; after a restart the sweep picks the queue up again.
"""
import asyncio
import logging
from collections.abc import Awaitable, Callable

logger = logging.getLogger(__name__)

# Returns the seconds until the user's queue needs another batch, or None.
RunBatch = Callable[[int, asyncio.Event], Awaitable[float | None]]
Sweep = Callable[["InlineJobs"], Awaitable[None]]

_CRASH_RETRY_SECONDS = 60


class InlineJobs:
    def __init__(
        self,
        run_batch: RunBatch,
        sweep: Sweep,
        *,
        sweep_interval_seconds: float,
        grace_seconds: float = 25,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self._run_batch = run_batch
        self._sweep = sweep
        self._interval = sweep_interval_seconds
        self._grace = grace_seconds
        self._sleep = sleep
        self._stopping = asyncio.Event()
        # The event loop keeps only weak references to tasks, so these are held.
        self._runs: dict[int, asyncio.Task] = {}
        self._run_again: set[int] = set()
        self._timers: dict[int, tuple[float, asyncio.Task]] = {}
        self._sweeper: asyncio.Task | None = None

    async def start(self) -> None:
        self._stopping.clear()
        self._sweeper = asyncio.create_task(self._sweep_forever())

    async def trigger(self, user_id: int, delay_seconds: float = 0) -> bool:
        if self._stopping.is_set():
            return False
        if delay_seconds > 0:
            self._schedule(user_id, delay_seconds)
        elif user_id in self._runs:
            self._run_again.add(user_id)
        else:
            self._runs[user_id] = asyncio.create_task(self._run(user_id))
        return True

    async def stop(self) -> None:
        """Stop between emails: batches see the event, and get time to finish one send."""
        self._stopping.set()
        idle = [task for _, task in self._timers.values()]
        if self._sweeper is not None:
            idle.append(self._sweeper)
        for task in idle:
            task.cancel()
        running = list(self._runs.values())
        if running:
            _, stuck = await asyncio.wait(running, timeout=self._grace)
            for task in stuck:
                task.cancel()
        await asyncio.gather(*idle, *running, return_exceptions=True)
        self._timers.clear()

    def _schedule(self, user_id: int, delay_seconds: float) -> None:
        """Keep one timer per user: the earliest."""
        due = asyncio.get_running_loop().time() + delay_seconds
        existing = self._timers.get(user_id)
        if existing is not None:
            if existing[0] <= due:
                return
            existing[1].cancel()
        self._timers[user_id] = (due, asyncio.create_task(self._later(user_id, delay_seconds)))

    async def _later(self, user_id: int, delay_seconds: float) -> None:
        await self._sleep(delay_seconds)
        self._timers.pop(user_id, None)
        await self.trigger(user_id)

    async def _run(self, user_id: int) -> None:
        try:
            while not self._stopping.is_set():
                self._run_again.discard(user_id)
                try:
                    retry_in = await self._run_batch(user_id, self._stopping)
                except Exception as exc:
                    # The message could repeat an address, so log the type only.
                    logger.error("Send batch for user %d failed: %s", user_id, type(exc).__name__)
                    retry_in = _CRASH_RETRY_SECONDS
                if retry_in == 0 or user_id in self._run_again:
                    continue
                if retry_in is not None and not self._stopping.is_set():
                    self._schedule(user_id, retry_in)
                break
        finally:
            self._runs.pop(user_id, None)

    async def _sweep_forever(self) -> None:
        while True:
            try:
                await self._sweep(self)
            except Exception as exc:
                logger.error("Sweep failed: %s", type(exc).__name__)
            await self._sleep(self._interval)
