"""Hearing of SIGTERM while a request is still being worked on."""
import asyncio
import signal

import pytest

from app import shutdown


@pytest.fixture
def server_handler():
    """Stands in for the handler uvicorn installs before the app starts."""
    received = []

    def handler(signum, frame):
        received.append(signum)

    before = signal.signal(signal.SIGTERM, handler)
    yield handler, received
    signal.signal(signal.SIGTERM, before)


@pytest.mark.asyncio
async def test_a_signal_sets_the_event_and_still_reaches_the_server(server_handler):
    handler, received = server_handler

    with shutdown.watch_signals():
        assert not shutdown.stopping().is_set()
        signal.raise_signal(signal.SIGTERM)
        await asyncio.wait_for(shutdown.stopping().wait(), timeout=5)

    assert received == [signal.SIGTERM]
    assert signal.getsignal(signal.SIGTERM) is handler


@pytest.mark.asyncio
async def test_each_start_begins_unstopped(server_handler):
    with shutdown.watch_signals():
        signal.raise_signal(signal.SIGTERM)
        await asyncio.wait_for(shutdown.stopping().wait(), timeout=5)

    with shutdown.watch_signals():
        assert not shutdown.stopping().is_set()
