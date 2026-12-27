"""Exercise the guild command group without logging in or opening a socket."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

import discord

from CommunityBot import Community, CommunityBot, save_json
from plan import StopSetup
from test_rebuild import FakeDiscord


class CommandTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.bot = SimpleNamespace(target=discord.Object(id=100), http=FakeDiscord(), rebuild_interval=0,
                                   user=SimpleNamespace(id=701))
        self.commands = Community(self.bot, self.root)
        self.owner = self.interaction()

    def interaction(self, user_id=700, guild_id=100):
        return SimpleNamespace(guild_id=guild_id, guild=SimpleNamespace(owner_id=700),
                               user=SimpleNamespace(id=user_id), response=AsyncMock(), followup=AsyncMock())

    async def invoke(self, command, *args):
        handler = self.commands.get_command(command)
        await handler.callback(self.commands, self.owner, *args)

    async def test_every_command_is_scoped_to_the_guild_owner(self):
        for command in self.commands.commands:
            self.assertTrue(await command._check_can_run(self.owner))
            for other in [self.interaction(444), self.interaction(700, 999)]:
                self.assertFalse(await command._check_can_run(other))
                other.response.send_message.assert_awaited_once()
                self.assertTrue(other.response.send_message.await_args.kwargs["ephemeral"])

    async def test_tree_can_serialize_without_privileged_intents(self):
        async with CommunityBot(100, self.root) as bot:
            bot.tree.add_command(self.commands, guild=bot.target)
            self.assertFalse(bot.tree.get_commands())
            self.assertFalse(bot.intents.members or bot.intents.message_content or bot.intents.presences)
            data = self.commands.to_dict(bot.tree)
            self.assertEqual({c["name"] for c in data["options"]},
                             {"preview", "apply", "pause", "resume", "status", "discard"})

    async def test_only_confirmed_preview_starts_the_background_worker(self):
        await self.invoke("preview")
        preview = self.commands.preview_plan
        self.assertTrue(self.owner.followup.send.await_args.kwargs["ephemeral"])
        self.assertFalse(self.commands.path.exists())
        with self.assertRaises(StopSetup):
            await self.invoke("apply", "wrong")
        self.assertEqual(self.bot.http.audit, [])
        phrase = "REBUILD " + preview["code"]
        await self.invoke("apply", phrase)
        await self.commands.task
        self.assertEqual(self.commands.job["state"], "done")
        self.assertEqual(len(list(self.root.glob("plan-*.json"))), 1)
        with self.assertRaises(StopSetup):
            await self.invoke("apply", phrase)

    async def test_pause_resume_and_restart_preserve_the_saved_plan(self):
        await self.invoke("preview", False, False)
        await self.invoke("apply", "REBUILD " + self.commands.preview_plan["code"])
        await self.invoke("pause")
        with self.assertLogs("communitybot", level="ERROR"):
            await self.commands.task
        self.assertEqual(self.commands.job["state"], "paused")
        interrupted = dict(self.commands.job, state="running")
        save_json(self.commands.path, interrupted)
        self.commands = Community(self.bot, self.root)
        self.assertEqual(self.commands.job["state"], "paused")
        self.assertIsNone(self.commands.task)
        await self.invoke("resume")
        await self.commands.task
        self.assertEqual(self.bot.http.deleted, [])
        self.assertEqual(json.loads(self.commands.path.read_text(encoding="utf-8"))["state"], "done")

    async def test_discard_revokes_preview(self):
        await self.invoke("preview")
        phrase = "REBUILD " + self.commands.preview_plan["code"]
        await self.invoke("discard")
        with self.assertRaises(StopSetup):
            await self.invoke("apply", phrase)
        self.assertFalse(self.bot.http.audit)
