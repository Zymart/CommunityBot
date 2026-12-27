"""Exercise the same non-interactive settings used by a hosted Python process."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, AsyncMock

from CommunityBot import credentials, CommunityBot
from rebuild import Rebuild


class HostingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.env = Path(temp.name) / ".env"
        self.gid = "123456789012345678"

    @patch.dict(os.environ, {}, clear=True)
    def test_private_file_without_console(self):
        self.env.write_text(f"DISCORD_GUILD_ID={self.gid}\nDISCORD_TOKEN=sample\n", encoding="utf-8-sig")
        self.assertEqual(credentials(self.env, interactive=False), (int(self.gid), "sample"))

    @patch.dict(os.environ, {"DISCORD_TOKEN": "override"}, clear=True)
    def test_environment_overrides_file(self):
        self.env.write_text(f"DISCORD_TOKEN=sample\nDISCORD_GUILD_ID={self.gid}\n")
        self.assertEqual(credentials(self.env, interactive=False), (int(self.gid), "override"))

    @patch.dict(os.environ, {"BOT_TOKEN": "host-token"}, clear=True)
    def test_bothosting_variables_without_a_file(self):
        os.environ["DISCORD_GUILD_ID"] = self.gid
        self.assertEqual(credentials(self.env, interactive=False), (int(self.gid), "host-token"))

    @patch.dict(os.environ, {"BOT_TOKEN": "host-token", "DISCORD_TOKEN": " "}, clear=True)
    def test_host_token_overrides_old_file_and_blank_alias(self):
        self.env.write_text(f"DISCORD_TOKEN=old\nDISCORD_GUILD_ID={self.gid}\n")
        self.assertEqual(credentials(self.env, interactive=False), (int(self.gid), "host-token"))

    @patch.dict(os.environ, {"BOT_TOKEN": "alt", "DISCORD_TOKEN": "original"}, clear=True)
    def test_existing_explicit_discord_token_keeps_precedence(self):
        os.environ["DISCORD_GUILD_ID"] = self.gid
        self.assertEqual(credentials(self.env, interactive=False), (int(self.gid), "original"))

    @patch.dict(os.environ, {}, clear=True)
    def test_missing_variables_give_a_clear_error_without_prompting(self):
        with self.assertRaisesRegex(ValueError, "DISCORD_GUILD_ID"):
            credentials(self.env, interactive=False)
        self.env.write_text(f"DISCORD_GUILD_ID={self.gid}\n")
        with self.assertRaisesRegex(ValueError, "DISCORD_TOKEN"):
            credentials(self.env, interactive=False)


class PacingTest(unittest.IsolatedAsyncioTestCase):
    async def test_the_hosted_worker_spaces_its_calls(self):
        plan = dict(guild="1", code="demo", owner="2")
        worker = Rebuild(None, dict(plan=plan, created={}), None, interval=CommunityBot.rebuild_interval)
        with patch("rebuild.asyncio.sleep", new_callable=AsyncMock) as wait:
            await worker.request(AsyncMock(return_value=True))
            wait.assert_awaited_once_with(0.30)
