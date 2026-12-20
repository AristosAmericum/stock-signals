"""_AsyncBridge (src/execution/mcp_client.py): a coroutine that never returns
must not block the caller forever — run(timeout=) cancels it and raises
TimeoutError (2026-09-08: one half-open RH request froze the conductor for 5 h).
No network: pure asyncio."""
import asyncio

import pytest

from src.execution.mcp_client import (DEFAULT_CALL_TIMEOUT_S, DEFAULT_CONNECT_TIMEOUT_S,
                                      _AsyncBridge)


def test_bridge_returns_result_within_timeout():
    b = _AsyncBridge()
    try:
        async def quick():
            await asyncio.sleep(0.01)
            return 42
        assert b.run(quick(), timeout=5) == 42
    finally:
        b.close()


def test_bridge_times_out_and_cancels_hung_coroutine():
    b = _AsyncBridge()
    cancelled = asyncio.Event()
    try:
        async def hang():
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                cancelled.set()
                raise
        with pytest.raises(TimeoutError, match="timed out after 0s"):
            b.run(hang(), timeout=0.2)
        # the loop is still alive and the hung task was cancelled, not leaked
        assert b.run(asyncio.sleep(0, result="alive"), timeout=5) == "alive"
        assert b.run(asyncio.wait_for(cancelled.wait(), 5), timeout=6) is True
    finally:
        b.close()


def test_default_ceilings_are_finite():
    assert 0 < DEFAULT_CALL_TIMEOUT_S < DEFAULT_CONNECT_TIMEOUT_S
