"""Sequential Discord writes. The only deletion targets come from the approved snapshot."""

import asyncio
import logging

import discord
from discord.http import handle_message_parameters

from limits import with_limits
from plan import StopSetup, channel_info, inspect_roles, overwrites, require_admin

log = logging.getLogger("communitybot")


def new_job(plan):
    return dict(plan=plan, created={}, posted=[], renamed=[], removed=[],
                configured=False, pending=None, state="paused", detail="Ready to start")


def signature(rules):
    return sorted((str(r["id"]), int(r["type"]), int(r["allow"]), int(r["deny"])) for r in rules)


def matches(channel, spec, parent, rules):
    return (channel["type"] == spec["type"] and channel["name"] == spec["name"]
            and channel.get("parent_id") == parent
            and signature(channel.get("permission_overwrites", [])) == signature(rules))


def settings(plan, guild, created):
    """Only change settings needed for Community or to retire a referenced channel."""
    changes = {}
    if plan["community"]:
        if "COMMUNITY" not in guild["features"]:
            changes["features"] = guild["features"] + ["COMMUNITY"]
        changes.update(rules_channel_id=created["rules"],
                       public_updates_channel_id=created["discord-updates"],
                       verification_level=max(1, guild["verification_level"]),
                       explicit_content_filter=2)
    if plan["delete_old"]:
        old = {c["id"] for c in plan["original"]}
        for field, key in [("system_channel_id", "general"),
                           ("safety_alerts_channel_id", "discord-updates"),
                           ("afk_channel_id", None)]:
            if guild.get(field) in old:
                changes[field] = created[key] if key else None
    if "features" in changes:
        # Discord requires both Community channel IDs in the activation request.
        return changes
    return {k: v for k, v in changes.items() if guild.get(k) != v}


class Rebuild:
    def __init__(self, http, job, save, *, interval=0):
        self.interval = interval
        self.http = http
        self.job = job
        self.save = save
        self.plan = job["plan"]
        self.gid = self.plan["guild"]
        self.created = job["created"]
        # Checkpoints from the owner-only version have no separate requester.
        approver = self.plan.get("requester", self.plan["owner"])
        self.operator = job.get("operator", approver)
        title = "server owner" if approver == self.plan["owner"] else "administrator"
        self.approval = f'CommunityBot {self.plan["code"]} approved by {title} {approver}'
        self.reason = self.approval
        if self.operator != approver:
            self.reason += f" | resumed by {self.operator}"
        self.pause_requested_by = None

    def step(self, detail):
        self.job["detail"] = detail
        log.info("%s", detail)

    async def request(self, method, *args, **kwargs):
        async def call():
            if self.interval:
                await asyncio.sleep(self.interval)
            if self.pause_requested_by:
                raise StopSetup(f"Paused by {self.pause_requested_by}.")
            return await method(*args, **kwargs)

        def waiting(delay):
            log.warning("Rate limited. Waiting %.2f seconds before retrying.", delay)

        return await with_limits(call, on_wait=waiting)

    async def get_guild(self):
        g = await self.request(self.http.get_guild, self.gid, with_counts=False)
        if g["id"] != self.gid or g["owner_id"] != self.plan["owner"]:
            raise StopSetup("Server ownership changed. Discard this job.")
        if self.operator != g["owner_id"]:
            member = await self.request(self.http.get_member, self.gid, self.operator)
            require_admin(g, member)
        if (self.plan["was_community"] and "COMMUNITY" not in g["features"]
                or not self.plan["community"] and "COMMUNITY" in g["features"]):
            raise StopSetup("Community settings changed after preview. Review them before continuing.")
        return g

    async def get_channels(self):
        rows = await self.request(self.http.get_all_guild_channels, self.gid)
        return {c["id"]: c for c in rows}

    def validate_channels(self, channels, *, complete):
        for spec in self.plan["layout"]:
            key = spec["key"]
            if not complete and key not in self.created:
                continue
            c = channels.get(self.created.get(key))
            if not c or not matches(c, spec, self.created.get(spec.get("parent")),
                                    overwrites(self.plan, spec["access"])):
                raise StopSetup(f'New channel "{spec["name"]}" is missing or changed. '
                                "Check its name, category and permissions before resuming.")
        if self.plan["delete_old"]:
            for item in self.plan["original"]:
                current = channels.get(item["id"])
                if current and channel_info(current) != item:
                    raise StopSetup(f'Old channel {item["id"]} changed since preview. '
                                    "Restore it or discard and preview again.")

    async def recover_create(self, spec, channels, parent, rules):
        # A lost POST response must not turn into a duplicate or claim a user's channel.
        known = set(self.created.values()) | {c["id"] for c in self.plan["original"]}
        candidates = {cid for cid, c in channels.items() if cid not in known and
                      c["name"] == spec["name"] and c["type"] == spec["type"]
                      and c.get("parent_id") == parent}
        if not candidates:
            return None
        audit = await self.request(self.http.get_audit_logs, self.gid,
                                   user_id=self.plan["bot"], action_type=10)
        found = {e["target_id"] for e in audit["audit_log_entries"]
                 if (e.get("reason") or "").partition(" | resumed by ")[0] == self.approval
                 and e.get("target_id") in candidates}
        if len(found) != 1 or not matches(channels[next(iter(found))], spec, parent, rules):
            raise StopSetup(f'Unclear who created "{spec["name"]}". Check the audit log before resuming.')
        return found.pop()

    async def build(self, channels):
        for spec in self.plan["layout"]:
            key = spec["key"]
            if key in self.created:
                continue
            self.step("Creating " + spec["name"])
            parent = self.created.get(spec.get("parent"))
            rules = overwrites(self.plan, spec["access"])
            cid = None
            if self.job["pending"] == key:
                cid = await self.recover_create(spec, channels, parent, rules)
            if not cid:
                self.job["pending"] = key
                self.save(self.job)
                channel = await self.request(
                    self.http.create_channel, self.gid, spec["type"], name=spec["name"],
                    topic=spec.get("topic"), parent_id=parent,
                    permission_overwrites=rules, reason=self.reason,
                )
                cid = channel["id"]
            self.created[key] = cid
            self.job["pending"] = None
            self.save(self.job)

    async def publish(self):
        for index, (key, text) in enumerate(self.plan["posts"].items()):
            if key in self.job["posted"]:
                continue
            self.step("Posting to #" + key)
            content = text.format_map({k: f"<#{v}>" for k, v in self.created.items()})
            cid = self.created[key]
            previous = await self.request(self.http.logs_from, cid, 50)
            if not any(m["author"]["id"] == self.plan["bot"] and m["content"] == content
                       for m in previous):
                with handle_message_parameters(content, allowed_mentions=discord.AllowedMentions.none(),
                                               nonce=f'{self.plan["code"]}-{index}') as params:
                    await self.request(self.http.send_message, cid, params=params)
            self.job["posted"].append(key)
            self.save(self.job)

    async def roles(self, guild):
        member = await self.request(self.http.get_member, self.gid, self.plan["bot"])
        editable = inspect_roles(guild, member, self.plan["community"], self.plan["staff"],
                                 delete_old=self.plan["delete_old"])
        lookup = {r["id"]: r["name"] for r in editable}
        for change in self.plan["renames"]:
            rid = change["id"]
            if rid in self.job["renamed"]:
                continue
            if lookup.get(rid) not in (change["before"], change["after"]):
                raise StopSetup(f"Role {rid} has changed or is no longer editable. Check role order.")
        return lookup

    async def rename(self):
        lookup = await self.roles(await self.get_guild())
        for change in self.plan["renames"]:
            rid = change["id"]
            if rid in self.job["renamed"]:
                continue
            if lookup[rid] != change["after"]:
                self.step("Renaming role " + rid)
                await self.request(self.http.edit_role, self.gid, rid,
                                   name=change["after"], reason=self.reason)
            self.job["renamed"].append(rid)
            self.save(self.job)

    async def retire(self):
        # Only retire previewed IDs. Never sweep the current guild by channel name.
        old = sorted(self.plan["original"], key=lambda c: c["type"] == 4)
        for target in old:
            cid = target["id"]
            if cid in self.job["removed"]:
                continue
            if cid in self.created.values():
                raise StopSetup("Conflict between old and new channel IDs.")
            self.step("Retiring old channel " + cid)
            try:
                current = await self.request(self.http.get_channel, cid)
                if current.get("guild_id") != self.gid or channel_info(current) != target:
                    raise StopSetup(f"Channel {cid} changed. Nothing further will be deleted.")
                await self.request(self.http.delete_channel, cid, reason=self.reason)
            except discord.NotFound as exc:
                if exc.code != 10003:  # Unknown Channel, e.g. a lost DELETE response.
                    raise
            self.job["removed"].append(cid)
            self.save(self.job)

    async def run(self):
        self.step("Checking server, permissions, role hierarchy and channels")
        guild = await self.get_guild()
        await self.roles(guild)
        channels = await self.get_channels()
        self.validate_channels(channels, complete=False)
        await self.build(channels)
        self.validate_channels(await self.get_channels(), complete=True)
        await self.publish()
        await self.rename()
        self.step("Checking Discord Community settings")
        guild = await self.get_guild()
        fields = settings(self.plan, guild, self.created)
        if fields:
            if self.job["configured"]:
                raise StopSetup("Server settings changed after setup. Check Community channels.")
            await self.request(self.http.edit_guild, self.gid, reason=self.reason, **fields)
        if settings(self.plan, await self.get_guild(), self.created):
            raise StopSetup("Discord did not confirm the new settings. Review Community setup.")
        self.job["configured"] = True
        self.save(self.job)
        if self.plan["delete_old"]:
            self.step("Verifying replacements before retiring old channels")
            self.validate_channels(await self.get_channels(), complete=True)
            await self.retire()
        self.job["state"] = "done"
        self.step("Finished. Check the new welcome and rules channels.")
        self.save(self.job)
