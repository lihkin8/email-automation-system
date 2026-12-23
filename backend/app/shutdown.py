"""Tells a request's work that the server has been asked to stop.

Uvicorn waits for open requests before it runs the lifespan shutdown, so a send
batch made by /internal/jobs/send must hear of SIGTERM from the signal itself.
The handlers already installed, uvicorn's among them, still run.
"""
import asyncio
import contextlib
import signal
import threading

_stopping = asyncio.Event()


def stopping() -> asyncio.Event:
    """Set once the process has been asked to stop."""
    return _stopping


@contextlib.contextmanager
def watch_signals():
    """Watch for SIGTERM and SIGINT while the app runs, on the running loop."""
    global _stopping
    _stopping = event = asyncio.Event()
    # Signals can only be handled from the main thread.
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    loop = asyncio.get_running_loop()

    def chain(previous):
        def handle(signum, frame):
            loop.call_soon_threadsafe(event.set)
            if callable(previous):
                previous(signum, frame)
            else:  # The default action, which ends the process.
                signal.signal(signum, previous)
                signal.raise_signal(signum)

        return handle

    replaced = {}
    for signum in (signal.SIGTERM, signal.SIGINT):
        previous = signal.getsignal(signum)
        if callable(previous) or previous == signal.SIG_DFL:
            replaced[signum] = previous
            signal.signal(signum, chain(previous))
    try:
        yield
    finally:
        for signum, previous in replaced.items():
            signal.signal(signum, previous)
