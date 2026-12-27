"""Offline checks of preview scope, room visibility and owner confirmation."""

import unittest
from unittest.mock import patch

import discord

from plan import StopSetup, confirm, make_plan, overwrites, report


def role(role_id, position, title, *, managed=False, **permissions):
    return dict(id=str(role_id), position=position, name=title, managed=managed,
                permissions=str(discord.Permissions(**permissions).value))


def access_rules(preview, access):
    return {
        (rule["type"], rule["id"]): discord.PermissionOverwrite.from_pair(
            discord.Permissions(int(rule["allow"])), discord.Permissions(int(rule["deny"]))
        )
        for rule in overwrites(preview, access)
    }


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.guild = {
            "id": "100", "name": "Social Club", "owner_id": "701", "features": [],
            "roles": [
                role(100, 0, "@everyone", view_channel=True, read_message_history=True),
                role(110, 1, "Member"),
                role(115, 2, "Community · Volunteer"),
                role(120, 3, "Integration", managed=True),
                role(130, 4, "Older tie"),
                role(140, 4, "CommunityBot", managed=True, administrator=True),
                role(150, 4, "Newer tie"),
                role(160, 5, "Above bot"),
            ],
        }
        self.member = {"roles": ["140"]}
        self.channels = [
            {"id": "201", "name": "Lobby", "type": 4},
            {"id": "202", "name": "old-chat", "type": 0, "parent_id": "201"},
        ]

    def preview(self, **options):
        return make_plan(self.guild, self.member, self.channels, 702, **options)

    def test_only_unmanaged_lower_roles_with_new_names_are_planned(self):
        self.assertEqual(self.preview()["renames"], [
            {"id": "150", "before": "Newer tie", "after": "Community · Newer tie"},
            {"id": "110", "before": "Member", "after": "Community · Member"},
        ])
        self.assertEqual(self.guild["roles"][1]["name"], "Member")

    def test_bot_uses_highest_assigned_role_even_if_it_is_unmanaged(self):
        self.member["roles"].append("160")
        self.assertEqual([r["id"] for r in self.preview()["renames"]], ["130", "150", "110"])

    def test_missing_permissions_and_community_requirements(self):
        bot = next(r for r in self.guild["roles"] if r["id"] == "140")
        bot["permissions"] = "0"
        with self.assertRaisesRegex(StopSetup, "Administrator"):
            self.preview()
        with self.assertRaisesRegex(StopSetup, "manage_channels"):
            self.preview(enable_community=False)
        bot["permissions"] = str(discord.Permissions(
            manage_roles=True, manage_channels=True, send_messages=True,
            create_public_threads=True, create_private_threads=True,
            send_messages_in_threads=True,
        ).value)
        # @everyone supplies view_channel and read_message_history.
        self.assertFalse(self.preview(enable_community=False)["community"])
        self.guild["features"].append("COMMUNITY")
        with self.assertRaisesRegex(StopSetup, "manage_guild"):
            self.preview(enable_community=False)

    def test_staff_cannot_be_everyone_a_managed_role_or_an_unknown_id(self):
        for staff in ("100", "120", "999"):
            with self.subTest(staff=staff), self.assertRaises(StopSetup):
                self.preview(staff=staff)

    def test_public_inheritance_and_private_staff_visibility(self):
        preview = self.preview()
        self.assertEqual(overwrites(preview, "public"), [])
        staff = access_rules(preview, "staff")
        self.assertEqual(set(staff), {(0, "100"), (1, "702")})
        self.assertIs(staff[0, "100"].view_channel, False)
        self.assertIs(staff[1, "702"].view_channel, True)
        self.assertIs(staff[1, "702"].send_messages, True)

    def test_read_only_rooms_are_visible_but_block_messages_and_threads(self):
        preview = self.preview(staff="160")
        everyone = access_rules(preview, "readOnly")[0, "100"]
        self.assertIs(everyone.view_channel, True)
        self.assertIs(everyone.read_message_history, True)
        for permission in ("send_messages", "create_public_threads",
                           "create_private_threads", "send_messages_in_threads"):
            self.assertIs(getattr(everyone, permission), False)
        for access in ("staff", "readOnly"):
            rules = access_rules(preview, access)
            for target in ((1, "702"), (0, "160")):
                self.assertIs(rules[target].view_channel, True)
                self.assertIs(rules[target].send_messages, True)
                self.assertIs(rules[target].read_message_history, True)

    def test_original_targets_are_copied_and_new_channels_are_excluded(self):
        preview = self.preview()
        self.channels[1]["name"] = "changed"
        self.channels.append({"id": "203", "name": "new", "type": 0})
        self.assertEqual([c["name"] for c in preview["original"]], ["Lobby", "old-chat"])

    def test_no_plan_if_new_layout_would_exceed_the_channel_limit(self):
        capacity = 500 - len(self.preview()["layout"])
        self.channels = [dict(id=str(i), name="old", type=0) for i in range(capacity)]
        self.assertEqual(len(self.preview()["original"]), capacity)
        self.channels.append(dict(id="999", name="extra", type=0))
        with self.assertRaises(StopSetup):
            self.preview()

    def test_confirmation_bound_to_owner_server_phrase_and_deadline(self):
        preview = self.preview()
        phrase = "REBUILD " + preview["code"]
        with patch("plan.time.time", return_value=preview["timestamp"] + 599):
            confirm(preview, phrase, 100, 701)
            for args in ((preview, phrase, 100, 999), (preview, phrase, 999, 701),
                         (preview, phrase + "!", 100, 701), (None, phrase, 100, 701)):
                with self.subTest(args=args[1:]), self.assertRaises(StopSetup):
                    confirm(*args)
        with patch("plan.time.time", return_value=preview["timestamp"] + 601):
            with self.assertRaisesRegex(StopSetup, "expired"):
                confirm(preview, phrase, 100, 701)

    def test_report_distinguishes_deletion_from_additive_setup(self):
        destructive = report(self.preview(staff="160"))
        for detail in ("Social Club", "role 160", "PERMANENT DELETION", "old-chat",
                       "ID 202", "Community · Member", "#discord-updates", "welcome"):
            self.assertIn(detail, destructive)
        additive = report(self.preview(delete_old=False, enable_community=False))
        self.assertIn("KEEP ALL OLD CHANNELS", additive)
        self.assertNotIn("PERMANENT DELETION", additive)
        self.assertNotIn("Set up Discord Community", additive)


if __name__ == "__main__":
    unittest.main()
