"""Community setup for the owner and administrators of one Discord server."""

import argparse
import asyncio
import getpass
import io
import json
import logging
import os
from pathlib import Path
import sys
import tempfile

import discord
from discord import app_commands

from limits import with_limits
from plan import StopSetup, confirm, make_plan, report, require_admin
from rebuild import Rebuild, new_job

log = logging.getLogger("communitybot")


def save_json(path, data):
    """Replace the checkpoint only after the complete JSON is on disk."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as f:
        try:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            Path(f.name).unlink(missing_ok=True)
            raise
    try:
        os.replace(f.name, path)
    finally:
        Path(f.name).unlink(missing_ok=True)


def message(error):
    if isinstance(error, StopSetup):
        return str(error)
    if isinstance(error, discord.HTTPException):
        if error.status == 403:
            return ("Access denied. Check the bot's permissions, channel overrides, role order "
                    "and Community settings before resuming.")
        if error.status == 429:
            return "Discord blocked the request without a usable wait time. Check access before resuming."
        return f"Discord HTTP {error.status}, code {error.code}. {error.text[:450]}"
    if isinstance(error, OSError):
        return "Check the network and local checkpoint directory, then retry."
    return f"{type(error).__name__}. Check the Python console."


def summary(job):
    if not job:
        return "No setup yet. Start with /community preview."
    p = job["plan"]
    return (
        f'**{job["state"].upper()}**  ·  {job["detail"]}\n'
        f'Created {len(job["created"])}/{len(p["layout"])} channels and categories  ·  '
        f'Posted {len(job["posted"])}/{len(p["posts"])} messages\n'
        f'Renamed {len(job["renamed"])}/{len(p["renames"])} roles  ·  '
        f'Retired {len(job["removed"])}/{len(p["original"]) if p["delete_old"] else 0} old channels and categories'
    )


class Community(app_commands.Group, name="community", description="Set up a general-purpose community"):
    def __init__(self, bot, folder):
        super().__init__(guild_only=True, default_permissions=discord.Permissions(administrator=True))
        self.bot = bot
        self.path = folder / "current.json"
        self.previews = {}
        self.job = None
        self.task = None
        self.worker = None
        self.reviewing = False
        if self.path.exists():
            self.job = json.loads(self.path.read_text(encoding="utf-8"))
            if self.job["state"] == "running":
                self.job.update(state="paused", detail="Interrupted. Use /community resume to continue.")
                self.save(self.job)
            log.info("%s", summary(self.job))

    def save(self, job):
        save_json(self.path, job)

    def active(self):
        return self.job and self.job["state"] in {"running", "paused"}

    async def interaction_check(self, interaction: discord.Interaction):
        if (interaction.guild_id != self.bot.target.id or not interaction.guild
                or (interaction.user.id != interaction.guild.owner_id
                    and not interaction.permissions.administrator)):
            await interaction.response.send_message(
                "Only the server owner or a member with Administrator permission can do that.",
                ephemeral=True,
            )
            return False
        return True

    async def on_error(self, interaction, error):
        if isinstance(error, app_commands.CheckFailure) and interaction.response.is_done():
            return  # The permission check already replied.
        cause = getattr(error, "original", error)
        if not isinstance(cause, (StopSetup, discord.HTTPException)):
            log.error("Command failed", exc_info=cause)
        if interaction.response.is_done():
            await interaction.followup.send(message(cause), ephemeral=True)
        else:
            await interaction.response.send_message(message(cause), ephemeral=True)

    @app_commands.command(description="Review the exact changes privately. No server changes are made.")
    @app_commands.describe(
        delete_old="Delete the reviewed old channels and categories after setup (default True)",
        enable_community="Turn on Discord Community if needed (default True). Never switches it off.",
        staff="Optional role that can see staff rooms and publish news. Defaults to admins only.",
    )
    async def preview(self, interaction: discord.Interaction, delete_old: bool = True,
                      enable_community: bool = True, staff: discord.Role | None = None):
        if self.active() or self.reviewing:
            raise StopSetup("A setup or preview is pending. Check /community status.")
        self.reviewing = True
        self.previews.pop(interaction.user.id, None)
        try:
            await interaction.response.defer(ephemeral=True, thinking=True)
            http = self.bot.http
            gid = self.bot.target.id
            guild = await with_limits(lambda: http.get_guild(gid, with_counts=False))
            if guild["owner_id"] != str(interaction.user.id):
                member = await with_limits(lambda: http.get_member(gid, interaction.user.id))
                require_admin(guild, member)
            me = await with_limits(lambda: http.get_member(gid, self.bot.user.id))
            channels = await with_limits(lambda: http.get_all_guild_channels(gid))
            p = make_plan(guild, me, channels, self.bot.user.id, requester_id=interaction.user.id,
                          delete_old=delete_old,
                          enable_community=enable_community, staff=str(staff.id) if staff else None)
            warning = (f'**Permanently delete {len(p["original"])} old channels and categories** '
                       "including their messages and threads. This cannot be undone."
                       if delete_old else "**Keep all existing channels.**")
            setup = ("Set Community rules and updates, scan all media and require at least verified email."
                     if p["community"] else "Leave Discord Community off.")
            text = (
                f'**Community setup for {discord.utils.escape_markdown(p["server"])}**\n'
                f'Create {len(p["layout"])} rooms and categories, post {len(p["posts"])} starter messages '
                f'and rename {len(p["renames"])} roles.\n{setup}\n\n{warning}\n'
                "Review the attached list first. Check integrations and onboarding before rebuilding.\n\n"
                f'Within 10 minutes run **/community apply** with confirmation `REBUILD {p["code"]}`.'
            )
            attachment = discord.File(io.BytesIO(report(p).encode("utf-8")), filename="CommunityBot-plan.txt")
            await interaction.followup.send(text, file=attachment, ephemeral=True)
            self.previews[interaction.user.id] = p
        finally:
            self.reviewing = False

    def start(self, job):
        if self.task and not self.task.done():
            raise StopSetup("Setup is already running.")
        job = {**job, "state": "running", "detail": "Starting"}
        self.save(job)
        self.job = job
        self.worker = Rebuild(self.bot.http, job, self.save, interval=self.bot.rebuild_interval)
        self.task = asyncio.create_task(self.execute(), name="CommunityBot setup")

    async def execute(self):
        try:
            await self.worker.run()
        except Exception as error:
            last = self.job["detail"]
            self.job.update(state="paused", detail=f"{last} · {message(error)}")
            log.error("%s", summary(self.job), exc_info=not isinstance(error, (StopSetup, discord.HTTPException)))
            self.save(self.job)
        else:
            log.info("%s", summary(self.job))

    @app_commands.command(description="Apply your latest preview using its exact confirmation phrase.")
    async def apply(self, interaction: discord.Interaction, confirmation: str):
        if self.active() or self.reviewing:
            raise StopSetup("A setup or preview is pending. Check /community status.")
        p = self.previews.get(interaction.user.id)
        confirm(p, confirmation, interaction.guild_id, interaction.user.id)
        save_json(self.path.with_name(f'plan-{p["timestamp"]}-{p["code"]}.json'), p)
        self.start(new_job(p))
        self.previews.clear()  # Starting a setup invalidates every other preview of the old layout.
        await interaction.response.send_message(
            "Setup started. Use /community status from any available channel, or /community pause.",
            ephemeral=True,
        )

    @app_commands.command(description="See setup progress, including any paused step.")
    async def status(self, interaction: discord.Interaction):
        text = summary(self.job)
        if interaction.user.id in self.previews:
            text += "\nYou have a preview. Run /community preview to replace it."
        await interaction.response.send_message(text, ephemeral=True)

    @app_commands.command(description="Pause after the current Discord request finishes.")
    async def pause(self, interaction: discord.Interaction):
        if not self.task or self.task.done():
            raise StopSetup("No setup is running.")
        self.worker.pause_requested_by = interaction.user.id
        await interaction.response.send_message(
            "Pause requested. A rate-limited request may finish first. Check /community status.",
            ephemeral=True,
        )

    @app_commands.command(description="Continue a previously approved job after a pause or restart.")
    async def resume(self, interaction: discord.Interaction):
        if not self.job or self.job["state"] != "paused":
            raise StopSetup("No paused setup to resume.")
        p = self.job["plan"]
        if (p["guild"], p["owner"], p["bot"]) != (
                str(interaction.guild_id), str(interaction.guild.owner_id), str(self.bot.user.id)):
            raise StopSetup("The saved setup belongs to a different server, owner or bot.")
        self.start({**self.job, "operator": str(interaction.user.id)})
        await interaction.response.send_message("Resuming. Check /community status.", ephemeral=True)

    @app_commands.command(description="Forget a preview or abandon a paused job. Changes already made will stay.")
    async def discard(self, interaction: discord.Interaction):
        if self.reviewing or (self.task and not self.task.done()):
            raise StopSetup("Wait for the preview, or pause the job first.")
        self.previews.pop(interaction.user.id, None)
        if self.active():
            self.job.update(state="abandoned", detail=f"Stopped by {interaction.user.id}. Completed changes remain.")
            self.save(self.job)
        await interaction.response.send_message("Discarded. Existing changes remain.", ephemeral=True)


class CommunityBot(discord.Client):
    # Leave headroom for slash commands on shared hosting.
    rebuild_interval = 0.30

    def __init__(self, guild_id, data_dir):
        super().__init__(intents=discord.Intents(guilds=True),
                         allowed_mentions=discord.AllowedMentions.none())
        self.target = discord.Object(id=guild_id)
        self.data_dir = data_dir
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        folder = self.data_dir / str(self.target.id) / str(self.user.id)
        self.tree.add_command(Community(self, folder), guild=self.target)
        try:
            await with_limits(lambda: self.tree.sync(guild=self.target))
        except discord.Forbidden:
            print("Cannot register commands. Check the server ID and install this bot with applications.commands.")
            print(discord.utils.oauth_url(self.user.id, guild=self.target,
                                         scopes=["bot", "applications.commands"]))
            raise

    async def on_ready(self):
        log.info("Connected as %s. Server %s. Owner and admins can use /community preview.",
                 self.user, self.target.id)

    async def close(self):
        if hasattr(self, "tree"):
            group = self.tree.get_command("community", guild=self.target)
            if group and group.task and not group.task.done():
                group.task.cancel()
                await asyncio.gather(group.task, return_exceptions=True)
        await super().close()


def demo():
    """Exercise the actual plan generator on a fictional server without signing in."""
    guild = dict(id="1", owner_id="2", name="Community Hub (offline demo)", features=[], roles=[
        dict(id="1", name="@everyone", position=0, managed=False, permissions="0"),
        dict(id="3", name="CommunityBot", position=4, managed=True, permissions="8"),
        dict(id="4", name="Moderator", position=2, managed=False, permissions="0"),
        dict(id="5", name="Volunteer", position=1, managed=False, permissions="0"),
    ])
    plan = make_plan(guild, {"roles": ["3"]}, [dict(id="10", name="old-chat", type=0)], 6, staff="4")
    print(report(plan))
    print("Demo complete. No Discord connection or changes.")


def credentials(env_file, *, interactive):
    """Host variables take priority over the local .env file."""
    values = {}
    if env_file.is_file():
        from dotenv import dotenv_values

        values = dotenv_values(env_file, encoding="utf-8-sig", interpolate=False)
    gid = (os.getenv("DISCORD_GUILD_ID") or values.get("DISCORD_GUILD_ID") or "").strip()
    token = next((value.strip() for source in (os.environ, values)
                  for name in ("DISCORD_TOKEN", "BOT_TOKEN")
                  if (value := source.get(name)) and value.strip()), "")
    if interactive and not env_file.is_file():
        gid = gid or input("Discord server ID: ").strip()
    if not gid.isascii() or not gid.isdecimal() or not 16 <= len(gid) <= 20:
        raise ValueError("Set DISCORD_GUILD_ID to the numeric server ID in .env or the environment.")
    if not token and interactive and not env_file.is_file():
        token = getpass.getpass("Discord bot token (hidden): ").strip()
    if not token:
        raise ValueError("Set BOT_TOKEN or DISCORD_TOKEN as a private variable on your host or in .env.")
    return int(gid), token


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="Preview an example server offline")
    args = parser.parse_args()
    if args.demo:
        demo()
        return 0
    print("CommunityBot  |  Discord community setup\n"
          "Keep your bot token private. Setup requires owner or administrator confirmation in Discord.")
    try:
        gid, token = credentials(Path(__file__).with_name(".env"), interactive=sys.stdin.isatty())
    except ValueError as error:
        parser.error(str(error))
    root = Path(os.getenv("LOCALAPPDATA") or os.getenv("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    bot = CommunityBot(gid, root / "CommunityBot")
    try:
        bot.run(token, log_handler=None, reconnect=True)
    except discord.LoginFailure:
        print("Discord did not accept the bot token. Copy a valid bot token from the Developer Portal.")
        return 1
    except discord.HTTPException as error:
        print(message(error))
        return 1
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s")
    try:
        raise SystemExit(main())
    except (KeyboardInterrupt, EOFError):
        print("\nCommunityBot closed.")
