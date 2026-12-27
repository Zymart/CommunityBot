"""Wait for Discord rate limits that escape discord.py's built-in queue."""

import asyncio
import math
from collections.abc import Awaitable, Callable
from typing import TypeVar

import discord
from aiohttp import ClientError  # Provided by discord.py

T = TypeVar("T")


def _seconds(value) -> float | None:
    try:
        seconds = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return seconds if math.isfinite(seconds) and seconds >= 0 else None


async def _http_delay(error: discord.HTTPException, fallback: float) -> float | None:
    response = error.response
    headers = response.headers
    delay = _seconds(headers.get("Retry-After"))
    if delay is not None:
        return delay

    # HTTPException.text only contains Discord's message. The cached JSON
    # response can still contain a fractional retry_after in seconds.
    if "application/json" in headers.get("Content-Type", "").lower():
        try:
            body = await response.json()
        except (ClientError, ValueError):
            body = None
        if isinstance(body, dict):
            delay = _seconds(body.get("retry_after"))
            if delay is not None:
                return delay
            if headers.get("Via"):
                return fallback

    if headers.get("X-RateLimit-Bucket") and not error.text.lstrip().startswith("<"):
        return fallback
    return None  # Unknown block or challenge page. Let the job pause.


async def with_limits(
    call: Callable[[], Awaitable[T]],
    *,
    on_wait: Callable[[float], None] | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> T:
    """Run one API operation. Only retry explicitly rate-limited requests."""
    fallback = 5.0
    while True:
        try:
            return await call()
        except discord.RateLimited as error:
            delay = _seconds(error.retry_after)
            if delay is None:
                delay = fallback
        except discord.HTTPException as error:
            if error.status != 429:
                raise
            delay = await _http_delay(error, fallback)
            if delay is None:
                raise

        # Cap only our fallback. Discord's own delay always takes priority.
        wait = max(1.0, delay) + 0.25
        if on_wait is not None:
            on_wait(wait)
        await sleep(wait)
        fallback = min(fallback * 2, 300.0)
