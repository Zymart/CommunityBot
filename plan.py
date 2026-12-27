"""Build a reviewable, immutable list of targets before doing any Discord writes."""

import secrets
import time

import discord

from layout import categories, role_name, welcome_posts


class StopSetup(Exception):
    """An actionable reason to stop before doing further work."""


def channel_info(channel):
    return {k: channel.get(k) for k in ("id", "name", "type", "parent_id")}


def rank(role):
    # Discord breaks ties in favour of older (smaller) role IDs.
    return role["position"], -int(role["id"])


def member_access(guild, member):
    """Resolve server-wide permissions from current Discord role IDs and flags."""
    assigned = set(member["roles"]) | {guild["id"]}
    mine = [r for r in guild["roles"] if r["id"] in assigned]
    perms = discord.Permissions.none()
    for r in mine:
        perms.value |= int(r["permissions"])
    return mine, perms


def require_admin(guild, member):
    if not member_access(guild, member)[1].administrator:
        raise StopSetup("The person running setup needs the Administrator permission.")


def inspect_roles(guild, member, enable, staff, *, delete_old=False):
    roles = guild["roles"]
    mine, perms = member_access(guild, member)
    if not perms.administrator:
        if enable and "COMMUNITY" not in guild["features"]:
            raise StopSetup("Enabling Discord Community requires Administrator. "
                            "Enable it yourself first or set enable_community to False.")
        needed = ["manage_roles", "manage_channels", "view_channel", "send_messages",
                  "read_message_history", "create_public_threads", "create_private_threads",
                  "send_messages_in_threads"]
        retiring_settings = delete_old and any(guild.get(k) for k in
            ("system_channel_id", "afk_channel_id", "safety_alerts_channel_id"))
        if enable or "COMMUNITY" in guild["features"] or retiring_settings:
            needed.append("manage_guild")
        missing = [name for name in needed if not getattr(perms, name)]
        if missing:
            raise StopSetup("Missing bot permissions: " + ", ".join(missing))
    if staff and not any(r["id"] == staff and staff != guild["id"] and not r["managed"]
                         for r in roles):
        raise StopSetup("Pick an existing staff role other than @everyone or a managed role.")
    top = max(mine, key=rank)
    return [r for r in sorted(roles, key=rank, reverse=True)
            if r["id"] != guild["id"] and not r["managed"] and rank(r) < rank(top)]


def overwrite(target, member=False, **values):
    allow, deny = discord.PermissionOverwrite(**values).pair()
    return {"id": target, "type": int(member), "allow": str(allow.value), "deny": str(deny.value)}


def overwrites(plan, access):
    if access == "public":
        # Inherit existing server permissions, including any verification gate.
        return []
    restrictions = ({"view_channel": False} if access == "staff" else
                    dict(view_channel=True, read_message_history=True, send_messages=False,
                         create_public_threads=False,
                         create_private_threads=False, send_messages_in_threads=False))
    publish = dict(view_channel=True, send_messages=True, read_message_history=True)
    rules = [overwrite(plan["guild"], **restrictions),
             overwrite(plan["bot"], member=True, **publish)]
    if plan["staff"]:
        rules.append(overwrite(plan["staff"], **publish))
    return rules


def make_plan(guild, member, channels, bot_id, *, requester_id=None, delete_old=True,
              enable_community=True, staff=None):
    community = enable_community or "COMMUNITY" in guild["features"]
    editable = inspect_roles(guild, member, community, staff, delete_old=delete_old)
    renames = []
    for i, role in enumerate(editable):
        name = role_name(role, i)
        if name != role["name"]:
            renames.append(dict(id=role["id"], before=role["name"], after=name))
    layout = []
    for cat in categories:
        layout.append(dict(key=cat["key"], name=cat["name"], access=cat["access"], type=4))
        for child in cat["channels"]:
            layout.append({**child, "type": {"text": 0, "voice": 2}[child["type"]],
                           "parent": cat["key"]})
    if len(channels) + len(layout) > 500:
        raise StopSetup(f"Make room for {len(layout)} new channels and categories before rebuilding.")
    return dict(
        guild=guild["id"], server=guild["name"], owner=guild["owner_id"], bot=str(bot_id),
        requester=str(requester_id) if requester_id is not None else guild["owner_id"],
        staff=staff, community=community, was_community="COMMUNITY" in guild["features"],
        delete_old=delete_old, original=[channel_info(c) for c in channels],
        renames=renames, layout=layout, posts=welcome_posts.copy(),
        code=secrets.token_hex(4).upper(), timestamp=int(time.time()),
    )


def confirm(plan, phrase, guild_id, requester_id):
    if not plan or plan["guild"] != str(guild_id) or plan["requester"] != str(requester_id):
        raise StopSetup("Run /community preview first. Only you can confirm your own preview.")
    if time.time() - plan["timestamp"] > 600:
        raise StopSetup("Preview expired. Run /community preview again.")
    if phrase.strip() != "REBUILD " + plan["code"]:
        raise StopSetup("Enter the exact confirmation from your latest preview.")


def report(plan):
    lines = [
        f'CommunityBot  |  {plan["server"]}  ({plan["guild"]})',
        "Only the owner or administrator who requested this preview can approve it.",
        "",
        "CREATE FIRST",
    ]
    for item in plan["layout"]:
        kind = {4: "Category", 0: "  Text", 2: "  Voice"}[item["type"]]
        lines.append(f'{kind}   {item["name"]}   [{item["access"]}]')
    lines += [
        "", "Public rooms inherit server permissions. Read-only rooms restrict posting.",
        "Staff and publishing access: administrators, this bot" +
        (f' and role {plan["staff"]}.' if plan["staff"] else "."),
        "Starter messages: " + ", ".join(plan["posts"]),
    ]
    if plan["community"]:
        lines += [
            "", "Set up Discord Community with #rules and private #discord-updates.",
            "Require at least verified email, scan media from every member.",
        ]
    lines += ["", "ROLE RENAMES   |   Permissions, positions and membership stay unchanged."]
    lines += [f'{r["before"]!r} -> {r["after"]!r}  ({r["id"]})' for r in plan["renames"]] or ["None"]
    if plan["delete_old"]:
        lines += [
            "", "PERMANENT DELETION   |   Old channels and categories visible to this bot",
            "Includes messages, threads, forum posts and attachments. No recovery or backup.",
            "Existing invites, integrations, events and onboarding may need to be updated.",
            "If affected, move system messages to #general, safety alerts to #discord-updates",
            "and clear the old AFK channel. Channels created after this preview are excluded.",
        ]
    else:
        lines += ["", "KEEP ALL OLD CHANNELS"]
    lines += [f'{c["name"]!r}   (ID {c["id"]}, parent {c["parent_id"] or "-"}, type {c["type"]})'
              for c in plan["original"]]
    lines += ["", "STARTER MESSAGES"]
    for key, text in plan["posts"].items():
        lines += ["", "#" + key, text]
    return "\n".join(lines) + "\n"
