import re
import unittest

from layout import categories, role_name, welcome_posts


class LayoutTests(unittest.TestCase):
    def setUp(self):
        self.channels = [ch for cat in categories for ch in cat["channels"]]
        self.by_key = {ch["key"]: ch for ch in self.channels}

    def test_unique_keys_names_and_explicit_access(self):
        entries = categories + self.channels
        self.assertEqual(len({entry["key"] for entry in entries}), len(entries))
        for entry in entries:
            self.assertRegex(entry["key"], r"^[a-z][a-z0-9-]{0,21}$")
            self.assertTrue(0 < len(entry["name"].strip()) <= 100)
            self.assertIn(entry["access"], ("public", "readOnly", "staff"))
        for category in categories:
            for channel in category["channels"]:
                self.assertEqual(channel["access"], category["access"])
                self.assertIn(channel["type"], ("text", "voice"))
                if channel["type"] == "text":
                    self.assertRegex(channel["name"], r"^[a-z0-9-]+$")
                    self.assertTrue(0 < len(channel["topic"]) <= 1024)
                else:
                    self.assertNotIn("topic", channel)

    def test_required_text_channel_access(self):
        for key, access in {
            "welcome": "readOnly", "rules": "readOnly", "announcements": "readOnly",
            "general": "public", "discord-updates": "staff",
        }.items():
            self.assertEqual(self.by_key[key]["type"], "text")
            self.assertEqual(self.by_key[key]["access"], access)

    def test_posts_fit_and_link_only_to_visible_channels_without_pings(self):
        def replace_link(match):
            target = self.by_key[match.group(1)]
            self.assertNotEqual(target["access"], "staff")
            return "<#12345678901234567890>"

        self.assertTrue(welcome_posts["welcome"] and welcome_posts["rules"])
        for key, post in welcome_posts.items():
            self.assertEqual(self.by_key[key]["access"], "readOnly")
            self.assertEqual(self.by_key[key]["type"], "text")
            rendered = re.sub(r"\{([a-z0-9-]+)\}", replace_link, post)
            self.assertNotRegex(rendered, r"[@{}]")
            self.assertTrue(0 < len(rendered) <= 2000)

    def test_preserves_titles_and_permissions_across_reordering(self):
        role = {"id": "1", "name": "Community Helper", "permissions": "0"}
        before = role.copy()
        updated = role_name(role, 0)
        self.assertEqual(role, before)
        self.assertEqual(updated, "Community · Community Helper")
        self.assertEqual(role_name({**role, "name": updated}, 26), updated)
        self.assertEqual(role_name({**role, "permissions": "8"}, 1), updated)

    def test_long_titles_do_not_break_joined_emoji(self):
        original = "A" * 86 + "👩‍💻" + "B" * 8
        updated = role_name({"name": original}, 0)
        self.assertEqual(updated, "Community · " + "A" * 86 + "…")
        self.assertLessEqual(len(updated), 100)
        self.assertEqual(role_name({"name": updated}, 0), updated)
        self.assertEqual(len(role_name({"name": "B" * 88}, 0)), 100)


if __name__ == "__main__":
    unittest.main()
