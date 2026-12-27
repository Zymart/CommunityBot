import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord

from limits import with_limits


def http_error(status=429, headers=None, body=None):
    response = SimpleNamespace(
        status=status, headers=headers or {}, reason="test", json=AsyncMock(return_value=body)
    )
    return discord.HTTPException(response, body)


class LimitTests(unittest.IsolatedAsyncioTestCase):
    async def test_retries_until_success_and_preserves_long_delays(self):
        call = AsyncMock(side_effect=[
            discord.RateLimited(7200),
            http_error(headers={"Retry-After": "3.5"}),
            http_error(headers={"Content-Type": "application/json; charset=utf-8"},
                       body={"message": "Too many requests", "retry_after": 4.8}),
            "done",
        ])
        waits = []
        sleep = AsyncMock()
        result = await with_limits(call, on_wait=waits.append, sleep=sleep)
        self.assertEqual(result, "done")
        self.assertEqual(call.await_count, 4)
        self.assertEqual(waits, [7200.25, 3.75, 5.05])
        self.assertEqual([c.args[0] for c in sleep.await_args_list], waits)

    async def test_missing_timing_on_api_response_backs_off(self):
        errors = [
            http_error(headers={"Via": "gateway", "Content-Type": "application/json"},
                       body={"message": "You are being rate limited."})
            for _ in range(8)
        ]
        call = AsyncMock(side_effect=[*errors, "ok"])
        waits = []
        await with_limits(call, on_wait=waits.append, sleep=AsyncMock())
        self.assertEqual(waits, [5.25, 10.25, 20.25, 40.25, 80.25, 160.25, 300.25, 300.25])

    async def test_invalid_or_zero_delay_never_spins(self):
        call = AsyncMock(side_effect=[
            http_error(headers={"Retry-After": "nan", "X-RateLimit-Bucket": "abc"}),
            discord.RateLimited(0),
            None,
        ])
        waits = []
        await with_limits(call, on_wait=waits.append, sleep=AsyncMock())
        self.assertEqual(waits, [5.25, 1.25])

    async def test_does_not_retry_unrecognized_blocks_or_other_failures(self):
        for error in (
            http_error(body="<html>Access denied</html>"),
            http_error(401), http_error(403), http_error(404),
            http_error(503, headers={"Retry-After": "60"}),
            OSError("Interrupted request"),
        ):
            with self.subTest(error=error):
                call = AsyncMock(side_effect=[error, "unexpected retry"])
                sleep = AsyncMock()
                with self.assertRaises(type(error)) as caught:
                    await with_limits(call, sleep=sleep)
                self.assertIs(caught.exception, error)
                call.assert_awaited_once()
                sleep.assert_not_awaited()

    async def test_cancellation_stops_before_retry(self):
        call = AsyncMock(side_effect=[discord.RateLimited(2), "unexpected retry"])
        with self.assertRaises(asyncio.CancelledError):
            await with_limits(call, sleep=AsyncMock(side_effect=asyncio.CancelledError))
        call.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
