"""Exercise discord.py's real request builders, replacing the network with a fake guild."""

import json
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord
from discord.http import HTTPClient

from plan import StopSetup, make_plan
from rebuild import Rebuild, new_job


class FakeDiscord(HTTPClient):
    def __init__(self):
        self.guild = dict(
            id="100", name="Social Club", owner_id="700", features=["ANIMATED_ICON"],
            verification_level=0, explicit_content_filter=0,
            system_channel_id="201", afk_channel_id="202",
            roles=[
                dict(id="100", name="@everyone", position=0, managed=False, permissions="1024"),
                dict(id="101", name="Member", position=1, managed=False, permissions="2048"),
                dict(id="102", name="Integration", position=2, managed=True, permissions="0"),
                dict(id="103", name="Bot", position=3, managed=True, permissions="8"),
                dict(id="104", name="Founder", position=4, managed=False, permissions="8"),
            ],
        )
        self.member = {"roles": ["103"], "user": {"id": "701"}}
        self.admin = {"roles": ["104"], "user": {"id": "702"}}
        self.revoke_after_settings = False
        self.channels = {
            "200": dict(id="200", guild_id="100", type=4, name="Old"),
            "201": dict(id="201", guild_id="100", type=0, name="general", parent_id="200"),
            "202": dict(id="202", guild_id="100", type=2, name="AFK", parent_id="200"),
        }
        self.messages, self.audit, self.deleted, self.role_edits = [], [], [], []
        self.lose_response = None

    async def request(self, route, *, json=None, params=None, reason=None):
        path = route.url.removeprefix(route.BASE)
        result = self.dispatch(route.method, path.split("/")[1:], json, params, reason)
        if self.lose_response == (route.method, route.path):
            self.lose_response = None
            raise ConnectionError("Reply lost after write")
        return deepcopy(result)

    def dispatch(self, method, path, body, params, reason):
        match method, path:
            case "GET", ["guilds", "100"]:
                return self.guild
            case "GET", ["guilds", "100", "members", "701"]:
                return self.member
            case "GET", ["guilds", "100", "members", "702"]:
                return self.admin
            case "GET", ["guilds", "100", "channels"]:
                return list(self.channels.values())
            case "POST", ["guilds", "100", "channels"]:
                cid = str(300 + len(self.audit))
                self.channels[cid] = dict(id=cid, guild_id="100", **body)
                self.audit.append(dict(target_id=cid, reason=reason, user_id="701", action_type=10))
                return self.channels[cid]
            case "GET", ["guilds", "100", "audit-logs"]:
                return {"audit_log_entries": [e for e in self.audit
                        if e["user_id"] == params["user_id"] and e["action_type"] == params["action_type"]]}
            case "GET", ["channels", cid, "messages"]:
                return [m for m in self.messages if m["channel_id"] == cid]
            case "POST", ["channels", cid, "messages"]:
                self.messages.append(dict(channel_id=cid, author={"id": "701"}, **body))
                return self.messages[-1]
            case "PATCH", ["guilds", "100", "roles", rid]:
                self.role_edits.append((rid, body))
                role = next(r for r in self.guild["roles"] if r["id"] == rid)
                role.update(body)
                return role
            case "PATCH", ["guilds", "100"]:
                self.guild.update(body)
                if self.revoke_after_settings:
                    self.admin["roles"].clear()
                return self.guild
            case "GET", ["channels", cid]:
                if cid not in self.channels:
                    response = SimpleNamespace(status=404, reason="Not Found")
                    raise discord.NotFound(response, {"code": 10003, "message": "Unknown Channel"})
                return self.channels[cid]
            case "DELETE", ["channels", cid]:
                self.deleted.append(cid)
                return self.channels.pop(cid)
            case _:
                raise AssertionError((method, path))


class RebuildTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.http = FakeDiscord()
        self.start()

    def start(self, **options):
        self.plan = make_plan(self.http.guild, self.http.member,
                              list(self.http.channels.values()), 701, **options)
        self.save(new_job(self.plan))

    def save(self, job):
        self.saved = json.dumps(job)

    async def resume(self):
        job = json.loads(self.saved)
        await Rebuild(self.http, job, self.save).run()
        return job

    async def test_full_rebuild_preserves_unapproved_ids_and_role_permissions(self):
        h = self.http
        h.channels["203"] = dict(h.channels["201"], id="203", parent_id=None)
        original_roles = deepcopy(h.guild["roles"])
        job = await self.resume()
        self.assertEqual(job["state"], "done")
        created = job["created"]
        self.assertEqual(set(created), {c["key"] for c in self.plan["layout"]})
        self.assertEqual(set(h.channels), {"203", *created.values()})
        self.assertEqual(h.deleted, ["201", "202", "200"])
        new_name = "Community · Member"
        self.assertEqual(h.role_edits, [("101", {"name": new_name})])
        original_roles[1]["name"] = new_name
        self.assertEqual(h.guild["roles"], original_roles)
        self.assertEqual(h.guild["features"], ["ANIMATED_ICON", "COMMUNITY"])
        self.assertEqual(h.guild["rules_channel_id"], created["rules"])
        self.assertEqual(h.guild["public_updates_channel_id"], created["discord-updates"])
        self.assertEqual(h.guild["system_channel_id"], created["general"])
        self.assertIsNone(h.guild["afk_channel_id"])
        self.assertEqual(h.guild["verification_level"], 1)
        self.assertEqual(h.guild["explicit_content_filter"], 2)
        links = {k: f"<#{v}>" for k, v in created.items()}
        for message, (key, text) in zip(h.messages, self.plan["posts"].items(), strict=True):
            self.assertEqual(message["channel_id"], created[key])
            self.assertEqual(message["content"], text.format_map(links))
            self.assertEqual(message["allowed_mentions"]["parse"], [])

    async def test_additive_mode_leaves_old_channels_and_settings(self):
        self.start(delete_old=False, enable_community=False)
        old = deepcopy(self.http.channels)
        await self.resume()
        self.assertEqual(self.http.deleted, [])
        self.assertEqual(old, {k: self.http.channels[k] for k in old})
        self.assertEqual(self.http.guild["system_channel_id"], "201")
        self.assertNotIn("COMMUNITY", self.http.guild["features"])

    async def test_admin_can_rebuild_and_is_credited_in_the_audit_log(self):
        self.start(requester_id=702)
        self.assertEqual((self.plan["owner"], self.plan["requester"]), ("700", "702"))
        self.assertEqual((await self.resume())["state"], "done")
        self.assertEqual(self.http.deleted, ["201", "202", "200"])
        self.assertTrue(self.http.audit)
        for entry in self.http.audit:
            self.assertRegex(entry["reason"], r"\b702\b")

    async def test_admin_role_removed_after_settings_stops_deletion(self):
        self.start(requester_id=702)
        self.http.revoke_after_settings = True
        with self.assertRaises(StopSetup):
            await self.resume()
        self.assertIn("COMMUNITY", self.http.guild["features"])
        self.assertFalse(self.http.deleted)

    async def test_resuming_operator_must_still_be_an_administrator(self):
        job = json.loads(self.saved)  # The server owner originally approved this job.
        job["operator"] = "702"
        self.save(job)
        self.http.guild["roles"][-1]["permissions"] = "32"  # Manage Server only
        with self.assertRaises(StopSetup):
            await self.resume()
        self.assertFalse(self.http.audit)
        self.assertFalse(self.http.deleted)

    async def test_owner_transfer_invalidates_an_administrators_plan(self):
        self.start(requester_id=702)
        self.http.guild["owner_id"] = "703"
        with self.assertRaises(StopSetup):
            await self.resume()
        self.assertFalse(self.http.audit)
        self.assertFalse(self.http.deleted)

    async def test_lost_responses_resume_without_duplicate_writes(self):
        h = self.http
        for operation in [
            ("POST", "/guilds/{guild_id}/channels"),
            ("POST", "/channels/{channel_id}/messages"),
            ("PATCH", "/guilds/{guild_id}/roles/{role_id}"),
            ("PATCH", "/guilds/{guild_id}"),
            ("DELETE", "/channels/{channel_id}"),
        ]:
            self.assertEqual(h.deleted, [])
            h.lose_response = operation
            with self.assertRaises(ConnectionError):
                await self.resume()
        result = await self.resume()
        self.assertEqual(result["state"], "done")
        self.assertEqual(len(h.audit), len(self.plan["layout"]))
        self.assertEqual(len(h.messages), len(self.plan["posts"]))
        self.assertEqual(len(h.role_edits), 1)
        self.assertEqual(h.deleted, ["201", "202", "200"])

    async def test_missing_audit_proof_does_not_claim_an_existing_channel(self):
        self.http.lose_response = ("POST", "/guilds/{guild_id}/channels")
        with self.assertRaises(ConnectionError):
            await self.resume()
        self.http.audit[0]["reason"] = "Other setup"
        with self.assertRaises(StopSetup):
            await self.resume()
        self.assertEqual(len(self.http.audit), 1)
        self.assertFalse(self.http.deleted)

    async def test_missing_permission_overwrites_on_restart_stop_deletions(self):
        self.http.lose_response = ("PATCH", "/guilds/{guild_id}")
        with self.assertRaises(ConnectionError):
            await self.resume()
        updates = self.http.guild["public_updates_channel_id"]
        self.http.channels[updates]["permission_overwrites"] = []
        with self.assertRaises(StopSetup):
            await self.resume()
        self.assertFalse(self.http.deleted)

    async def test_unconfirmed_settings_pause_before_deletion_and_can_resume(self):
        # Simulate an accepted PATCH whose settings are absent on the next GET.
        with patch.object(self.http, "edit_guild", AsyncMock(return_value={})):
            with self.assertRaises(StopSetup):
                await self.resume()
        self.assertFalse(self.http.deleted)
        self.assertEqual((await self.resume())["state"], "done")
        self.assertEqual(len(self.http.audit), len(self.plan["layout"]))
        self.assertEqual(len(self.http.messages), len(self.plan["posts"]))

    async def test_existing_community_preserves_stricter_verification(self):
        h = self.http
        h.guild.update(features=["COMMUNITY"], verification_level=4,
                       rules_channel_id="201", safety_alerts_channel_id="201")
        self.start(enable_community=False)
        created = (await self.resume())["created"]
        self.assertEqual(h.guild["rules_channel_id"], created["rules"])
        self.assertEqual(h.guild["safety_alerts_channel_id"], created["discord-updates"])
        self.assertEqual(h.guild["verification_level"], 4)
        self.assertEqual(h.guild["features"], ["COMMUNITY"])

    async def test_bot_permission_loss_stops_before_first_write(self):
        self.http.member["roles"] = []
        with self.assertRaises(StopSetup):
            await self.resume()
        self.assertFalse(self.http.audit)
        self.assertFalse(self.http.deleted)

    async def test_wrong_guild_in_final_lookup_stops_deletion(self):
        self.http.channels["201"]["guild_id"] = "999"
        with self.assertRaises(StopSetup):
            await self.resume()
        self.assertFalse(self.http.deleted)


if __name__ == "__main__":
    unittest.main()
