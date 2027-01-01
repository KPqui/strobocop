"""Exact waiting, on Windows too: asyncio's own timer there steps in 15.6 ms, which put hits late and unevenly.
time.sleep is exact (Python 3.11+), so the wait happens in a helper thread."""

import asyncio
import os
import time
from concurrent.futures import ThreadPoolExecutor

_POOL = ThreadPoolExecutor(4, "nap") if os.name == "nt" else None


async def nap(seconds):
    if _POOL:
        await asyncio.get_running_loop().run_in_executor(_POOL, time.sleep, max(0.0, seconds))
    else:
        await asyncio.sleep(max(0.0, seconds))
