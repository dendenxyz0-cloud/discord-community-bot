import asyncio
import json
import logging
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
import time
from typing import Awaitable, Callable

import discord
from discord import app_commands
from discord.ext import commands

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("community-bot")

DB_PATH = Path(os.getenv("DATABASE_PATH", "data/bot.db"))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)


def _db() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def initialize_db() -> None:
    with _db() as con:
        con.execute("CREATE TABLE IF NOT EXISTS settings (guild_id TEXT PRIMARY KEY, value TEXT NOT NULL)")
        con.execute("CREATE TABLE IF NOT EXISTS autoroles (guild_id TEXT PRIMARY KEY, role_id TEXT NOT NULL)")
        con.execute("CREATE TABLE IF NOT EXISTS mutes (guild_id TEXT NOT NULL, user_id TEXT NOT NULL, expires_at REAL NOT NULL, PRIMARY KEY(guild_id, user_id))")
        con.execute("CREATE TABLE IF NOT EXISTS bans (guild_id TEXT NOT NULL, user_id TEXT NOT NULL, expires_at REAL, PRIMARY KEY(guild_id, user_id))")


def get_settings(guild_id: int) -> dict:
    with _db() as con:
        row = con.execute("SELECT value FROM settings WHERE guild_id = ?", (str(guild_id),)).fetchone()
    return json.loads(row["value"]) if row else {}


def save_settings(guild_id: int, settings: dict) -> None:
    with _db() as con:
        con.execute(
            "INSERT INTO settings(guild_id, value) VALUES(?, ?) "
            "ON CONFLICT(guild_id) DO UPDATE SET value=excluded.value",
            (str(guild_id), json.dumps(settings)),
        )


def get_autorole(guild_id: int) -> int | None:
    with _db() as con:
        row = con.execute("SELECT role_id FROM autoroles WHERE guild_id = ?", (str(guild_id),)).fetchone()
    return int(row["role_id"]) if row else None


def set_autorole(guild_id: int, role_id: int | None) -> None:
    with _db() as con:
        if role_id is None:
            con.execute("DELETE FROM autoroles WHERE guild_id = ?", (str(guild_id),))
        else:
            con.execute(
                "INSERT INTO autoroles(guild_id, role_id) VALUES(?, ?) "
                "ON CONFLICT(guild_id) DO UPDATE SET role_id=excluded.role_id",
                (str(guild_id), str(role_id)),
            )


def save_mute(guild_id: int, user_id: int, expires_at: float) -> None:
    with _db() as con:
        con.execute(
            "INSERT INTO mutes(guild_id, user_id, expires_at) VALUES(?, ?, ?) "
            "ON CONFLICT(guild_id, user_id) DO UPDATE SET expires_at=excluded.expires_at",
            (str(guild_id), str(user_id), expires_at),
        )


def delete_mute(guild_id: int, user_id: int) -> None:
    with _db() as con:
        con.execute("DELETE FROM mutes WHERE guild_id = ? AND user_id = ?", (str(guild_id), str(user_id)))


def list_mutes() -> list[sqlite3.Row]:
    with _db() as con:
        return con.execute("SELECT guild_id, user_id, expires_at FROM mutes").fetchall()


def save_ban(guild_id: int, user_id: int, expires_at: float | None) -> None:
    with _db() as con:
        con.execute(
            "INSERT INTO bans(guild_id, user_id, expires_at) VALUES(?, ?, ?) "
            "ON CONFLICT(guild_id, user_id) DO UPDATE SET expires_at=excluded.expires_at",
            (str(guild_id), str(user_id), expires_at),
        )


def delete_ban(guild_id: int, user_id: int) -> None:
    with _db() as con:
        con.execute("DELETE FROM bans WHERE guild_id = ? AND user_id = ?", (str(guild_id), str(user_id)))


def list_bans() -> list[sqlite3.Row]:
    with _db() as con:
        return con.execute("SELECT guild_id, user_id, expires_at FROM bans WHERE expires_at IS NOT NULL").fetchall()


async def require_guild_permission(interaction: discord.Interaction, permission: str) -> bool:
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        await interaction.response.send_message("This command can only be used in a server.", ephemeral=True)
        return False
    if not getattr(interaction.user.guild_permissions, permission, False):
        await interaction.response.send_message("You do not have permission to use this command.", ephemeral=True)
        return False
    return True


class ConfirmView(discord.ui.View):
    """One-shot confirmation UI for potentially disruptive operations."""

    def __init__(self, owner_id: int, action: Callable[[], Awaitable[str]], timeout: float = 60):
        super().__init__(timeout=timeout)
        self.owner_id = owner_id
        self.action = action
        self.message: discord.InteractionMessage | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("Only the administrator who started this action can confirm it.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Confirm", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(content="Confirmed. Processing within Discord's API rate limits…", view=self)
        try:
            result = await self.action()
            await interaction.followup.send(result, ephemeral=True)
        except discord.Forbidden:
            await interaction.followup.send("Discord rejected this action. Check the bot's permissions and role hierarchy.", ephemeral=True)
        except discord.HTTPException as exc:
            log.warning("Discord API error during confirmed action: %s", exc)
            await interaction.followup.send(f"Discord API error: {exc}", ephemeral=True)
        except Exception:
            log.exception("Confirmed action failed")
            await interaction.followup.send("The action failed unexpectedly; check the bot logs.", ephemeral=True)
        self.stop()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        for item in self.children:
            item.disabled = True
        await interaction.response.edit_message(content="Cancelled; no changes were made.", view=self)
        self.stop()

    async def on_timeout(self) -> None:
        for item in self.children:
            item.disabled = True
        if self.message:
            try:
                await self.message.edit(content="Confirmation expired; no changes were made.", view=self)
            except discord.HTTPException:
                pass


intents = discord.Intents.default()
intents.members = True
bot = commands.Bot(command_prefix="!", intents=intents)


@bot.event
async def on_ready() -> None:
    if not getattr(bot, "_synced", False):
        synced = await bot.tree.sync()
        log.info("Synced %d global application commands", len(synced))
        for guild in bot.guilds:
            guild_ref = discord.Object(id=guild.id)
            bot.tree.copy_global_to(guild=guild_ref)
            try:
                guild_synced = await bot.tree.sync(guild=guild_ref)
                log.info("Synced %d application commands to guild %s", len(guild_synced), guild.id)
            except discord.HTTPException:
                log.exception("Could not sync application commands to guild %s", guild.id)
        bot._synced = True
    if not getattr(bot, "_expiry_task", None) or bot._expiry_task.done():
        bot._expiry_task = asyncio.create_task(moderation_expiry_loop())
    log.info("Logged in as %s (%s) on %d guild(s)", bot.user, bot.user.id if bot.user else "?", len(bot.guilds))


async def moderation_expiry_loop() -> None:
    """Expire scheduled actions and renew 30-day timeouts before Discord's 28-day limit."""
    await bot.wait_until_ready()
    while not bot.is_closed():
        now = time.time()
        for row in list_mutes():
            guild = bot.get_guild(int(row["guild_id"]))
            if guild is None:
                continue
            user_id = int(row["user_id"])
            expires_at = float(row["expires_at"])
            member = guild.get_member(user_id)
            if member is None:
                try:
                    member = await guild.fetch_member(user_id)
                except discord.NotFound:
                    delete_mute(guild.id, user_id)
                    continue
                except discord.HTTPException:
                    continue
            try:
                if now >= expires_at:
                    await member.timeout(None, reason="Scheduled mute expired")
                    delete_mute(guild.id, user_id)
                elif expires_at - now <= 4 * 86400:
                    expiry_dt = datetime.fromtimestamp(expires_at, timezone.utc)
                    current_until = member.communication_disabled_until
                    if current_until is None or current_until < expiry_dt - timedelta(days=1):
                        await member.timeout(until=expiry_dt, reason="Renewing scheduled mute up to its configured expiry")
            except discord.HTTPException:
                log.exception("Could not process scheduled mute for %s in guild %s", user_id, guild.id)

        for row in list_bans():
            guild = bot.get_guild(int(row["guild_id"]))
            if guild is None or float(row["expires_at"]) > now:
                continue
            user_id = int(row["user_id"])
            try:
                await guild.unban(discord.Object(id=user_id), reason="Scheduled temporary ban expired")
            except discord.NotFound:
                pass
            except discord.HTTPException:
                log.exception("Could not expire scheduled ban for %s in guild %s", user_id, guild.id)
                continue
            delete_ban(guild.id, user_id)
        await asyncio.sleep(60)


@bot.event
async def on_member_join(member: discord.Member) -> None:
    role_id = get_autorole(member.guild.id)
    if role_id:
        role = member.guild.get_role(role_id)
        me = member.guild.me
        if role and me and me.guild_permissions.manage_roles and role < me.top_role and not role.managed:
            try:
                await member.add_roles(role, reason="Configured automatic join role")
            except discord.HTTPException:
                log.exception("Could not apply autorole %s to member %s", role_id, member.id)
        else:
            log.warning("Autorole %s is missing or above the bot's role in guild %s", role_id, member.guild.id)

    settings = get_settings(member.guild.id)
    welcome_id = settings.get("welcome_channel_id")
    channel = member.guild.get_channel(int(welcome_id)) if welcome_id else None
    if not isinstance(channel, discord.TextChannel):
        return

    embed = discord.Embed(
        title=settings.get("title") or "Welcome!",
        description=(settings.get("description") or "Welcome {member} to **{server}**!").replace(
            "{member}", member.mention
        ).replace("{server}", discord.utils.escape_markdown(member.guild.name)),
        color=discord.Color.from_rgb(22, 22, 22),
    )
    labels = [
        ("Dashboard", "dashboard_channel_id"),
        ("Rules", "rules_channel_id"),
        ("Announcements / Updates", "announcements_channel_id"),
        ("Methods", "methods_channel_id"),
        ("Tutorials", "tutorials_channel_id"),
    ]
    for label, key in labels:
        channel_id = settings.get(key)
        if channel_id:
            linked_channel = member.guild.get_channel(int(channel_id))
            if linked_channel:
                embed.add_field(name=label, value=linked_channel.mention, inline=False)
    if settings.get("image_url"):
        embed.set_image(url=settings["image_url"])
    if settings.get("thumbnail_url"):
        embed.set_thumbnail(url=settings["thumbnail_url"])
    footer_text = settings.get("footer_text")
    footer_icon = settings.get("footer_icon_url")
    if footer_text or footer_icon:
        embed.set_footer(text=footer_text, icon_url=footer_icon)
    embed.set_author(name=member.display_name, icon_url=member.display_avatar.url)
    try:
        await channel.send(embed=embed)
    except discord.HTTPException:
        log.exception("Could not post welcome message for member %s", member.id)


@bot.tree.command(name="purge", description="Delete a specified number of recent messages in this channel (with confirmation).")
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
@app_commands.describe(amount="Number of recent messages to delete (1–500)")
async def purge(interaction: discord.Interaction, amount: app_commands.Range[int, 1, 500]):
    if not await require_guild_permission(interaction, "administrator"):
        return
    channel = interaction.channel
    if not isinstance(channel, (discord.TextChannel, discord.Thread)):
        await interaction.response.send_message("Use this command in a text channel or thread.", ephemeral=True)
        return
    me = interaction.guild.me if interaction.guild else None
    if not me or not channel.permissions_for(me).manage_messages or not channel.permissions_for(me).read_message_history:
        await interaction.response.send_message("I need Manage Messages and Read Message History in this channel.", ephemeral=True)
        return

    async def delete_messages() -> str:
        deleted = await channel.purge(limit=amount, reason=f"Confirmed by {interaction.user} ({interaction.user.id})")
        return f"Deleted {len(deleted)} message(s). Discord applies its normal bulk-delete and API rate limits."

    view = ConfirmView(interaction.user.id, delete_messages)
    await interaction.response.send_message(
        f"Delete up to **{amount} recent message(s)** from {channel.mention}? This cannot be undone.",
        view=view,
        ephemeral=True,
    )
    view.message = await interaction.original_response()


@bot.tree.command(name="autorole", description="Set or disable the role automatically given to new members.")
@app_commands.guild_only()
@app_commands.default_permissions(manage_roles=True)
@app_commands.describe(role="Role to give to new members; leave empty to disable autorole")
async def autorole(interaction: discord.Interaction, role: discord.Role | None = None):
    if not await require_guild_permission(interaction, "manage_roles"):
        return
    guild = interaction.guild
    me = guild.me if guild else None
    if role:
        if role.is_default() or role.managed or not me or role >= me.top_role:
            await interaction.response.send_message("That role cannot be assigned: it must be below the bot's highest role and not managed or @everyone.", ephemeral=True)
            return
        if not me.guild_permissions.manage_roles:
            await interaction.response.send_message("I need the Manage Roles permission.", ephemeral=True)
            return
        set_autorole(guild.id, role.id)
        await interaction.response.send_message(f"Autorole set to {role.mention}. New members will receive it when they join.", ephemeral=True)
    else:
        set_autorole(guild.id, None)
        await interaction.response.send_message("Autorole disabled.", ephemeral=True)


@bot.tree.command(name="massrole", description="Offer to give a role to every eligible current human member (requires confirmation).")
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
@app_commands.describe(role="Role to add to current members")
async def massrole(interaction: discord.Interaction, role: discord.Role):
    if not await require_guild_permission(interaction, "administrator"):
        return
    guild = interaction.guild
    me = guild.me if guild else None
    if not guild or not me or not me.guild_permissions.manage_roles:
        await interaction.response.send_message("I need the Manage Roles permission.", ephemeral=True)
        return
    if role.is_default() or role.managed or role >= me.top_role:
        await interaction.response.send_message("That role cannot be assigned: it must be below the bot's highest role and not managed or @everyone.", ephemeral=True)
        return
    if not intents.members:
        await interaction.response.send_message("The members intent is not enabled in the bot.", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        members = [member async for member in guild.fetch_members(limit=None)]
    except discord.HTTPException as exc:
        await interaction.followup.send(f"Could not retrieve the member list: {exc}", ephemeral=True)
        return
    targets = [member for member in members if not member.bot and role not in member.roles]
    if not targets:
        await interaction.followup.send(f"No eligible members need {role.mention}.", ephemeral=True)
        return

    async def assign_role() -> str:
        completed = 0
        failed = 0
        semaphore = asyncio.Semaphore(4)

        async def add_one(member: discord.Member) -> bool:
            async with semaphore:
                try:
                    await member.add_roles(role, reason=f"Confirmed mass role by {interaction.user} ({interaction.user.id})")
                    return True
                except discord.HTTPException:
                    log.warning("Failed to assign role %s to member %s", role.id, member.id)
                    return False

        for offset in range(0, len(targets), 100):
            outcomes = await asyncio.gather(*(add_one(m) for m in targets[offset:offset + 100]))
            completed += sum(outcomes)
            failed += len(outcomes) - sum(outcomes)
        return (
            f"Finished assigning {role.mention}: **{completed}** succeeded, **{failed}** failed. "
            "Discord API rate limits were respected; large servers may take a while."
        )

    view = ConfirmView(interaction.user.id, assign_role, timeout=90)
    confirmation_message = await interaction.followup.send(
        f"Give {role.mention} to **{len(targets)} eligible human member(s)** in **{discord.utils.escape_markdown(guild.name)}**? "
        "This affects the whole server and cannot be undone automatically. Discord rate limits will apply.",
        view=view,
        ephemeral=True,
        wait=True,
    )
    view.message = confirmation_message


@bot.tree.command(name="mute", description="Apply a temporary Discord timeout (with a persistent scheduled expiry).")
@app_commands.guild_only()
@app_commands.default_permissions(moderate_members=True)
@app_commands.choices(duration=[
    app_commands.Choice(name="1 day", value="1d"),
    app_commands.Choice(name="3 days", value="3d"),
    app_commands.Choice(name="7 days", value="7d"),
    app_commands.Choice(name="15 days", value="15d"),
    app_commands.Choice(name="30 days", value="30d"),
])
async def mute(interaction: discord.Interaction, member: discord.Member, duration: app_commands.Choice[str]):
    if not await require_guild_permission(interaction, "moderate_members"):
        return
    guild = interaction.guild
    me = guild.me if guild else None
    if not me or not me.guild_permissions.moderate_members:
        await interaction.response.send_message("I need the Moderate Members permission.", ephemeral=True)
        return
    if member.id == guild.owner_id or member.top_role >= me.top_role:
        await interaction.response.send_message("I cannot timeout the server owner or a member with an equal/higher role than mine.", ephemeral=True)
        return
    days = int(duration.value.removesuffix("d"))
    expires_at = datetime.now(timezone.utc) + timedelta(days=days)
    native_until = min(expires_at, datetime.now(timezone.utc) + timedelta(days=28))
    try:
        await member.timeout(until=native_until, reason=f"{days}-day mute requested by {interaction.user} ({interaction.user.id})")
    except discord.HTTPException as exc:
        await interaction.response.send_message(f"Discord could not apply the timeout: {exc}", ephemeral=True)
        return
    save_mute(guild.id, member.id, expires_at.timestamp())
    note = " (the bot will renew the native timeout before Discord's 28-day ceiling)" if days == 30 else ""
    await interaction.response.send_message(f"Timed out {member.mention} for **{duration.value}**.{note}", ephemeral=True)


@bot.tree.command(name="unmute", description="Remove a member's Discord timeout and cancel its scheduled expiry.")
@app_commands.guild_only()
@app_commands.default_permissions(moderate_members=True)
async def unmute(interaction: discord.Interaction, member: discord.Member):
    if not await require_guild_permission(interaction, "moderate_members"):
        return
    guild = interaction.guild
    me = guild.me if guild else None
    if not me or not me.guild_permissions.moderate_members:
        await interaction.response.send_message("I need the Moderate Members permission.", ephemeral=True)
        return
    try:
        await member.timeout(None, reason=f"Unmuted by {interaction.user} ({interaction.user.id})")
    except discord.HTTPException as exc:
        await interaction.response.send_message(f"Discord could not remove the timeout: {exc}", ephemeral=True)
        return
    delete_mute(guild.id, member.id)
    await interaction.response.send_message(f"Removed the timeout from {member.mention}.", ephemeral=True)


@bot.tree.command(name="ban", description="Ban an account from this server, optionally for a fixed duration (requires confirmation).")
@app_commands.guild_only()
@app_commands.default_permissions(ban_members=True)
@app_commands.choices(duration=[
    app_commands.Choice(name="1 day", value="1d"),
    app_commands.Choice(name="3 days", value="3d"),
    app_commands.Choice(name="7 days", value="7d"),
    app_commands.Choice(name="15 days", value="15d"),
    app_commands.Choice(name="30 days", value="30d"),
    app_commands.Choice(name="Permanent", value="permanent"),
])
async def ban(interaction: discord.Interaction, user: discord.User, duration: app_commands.Choice[str]):
    if not await require_guild_permission(interaction, "ban_members"):
        return
    guild = interaction.guild
    me = guild.me if guild else None
    if not me or not me.guild_permissions.ban_members:
        await interaction.response.send_message("I need the Ban Members permission.", ephemeral=True)
        return
    target_member = guild.get_member(user.id)
    if target_member and (target_member.id == guild.owner_id or target_member.top_role >= me.top_role):
        await interaction.response.send_message("I cannot ban the server owner or a member with an equal/higher role than mine.", ephemeral=True)
        return
    expires_at = None if duration.value == "permanent" else (datetime.now(timezone.utc) + timedelta(days=int(duration.value.removesuffix("d")))).timestamp()
    expiry_label = "permanently" if expires_at is None else f"for **{duration.value}**"

    async def apply_ban() -> str:
        await guild.ban(user, reason=f"Confirmed {duration.value} ban by {interaction.user} ({interaction.user.id})")
        save_ban(guild.id, user.id, expires_at)
        return f"Banned **{discord.utils.escape_markdown(str(user))}** {expiry_label} from **{discord.utils.escape_markdown(guild.name)}**. This is a ban from this server only."

    view = ConfirmView(interaction.user.id, apply_ban)
    await interaction.response.send_message(
        f"Confirm banning **{discord.utils.escape_markdown(str(user))}** {expiry_label} from **{discord.utils.escape_markdown(guild.name)}**? "
        "This is a server-specific Discord ban; it cannot IP-ban a device or automatically ban other accounts.",
        view=view,
        ephemeral=True,
    )
    view.message = await interaction.original_response()


@bot.tree.command(name="unban", description="Remove a server ban and cancel any scheduled automatic unban.")
@app_commands.guild_only()
@app_commands.default_permissions(ban_members=True)
async def unban(interaction: discord.Interaction, user: discord.User):
    if not await require_guild_permission(interaction, "ban_members"):
        return
    guild = interaction.guild
    me = guild.me if guild else None
    if not me or not me.guild_permissions.ban_members:
        await interaction.response.send_message("I need the Ban Members permission.", ephemeral=True)
        return
    try:
        await guild.unban(user, reason=f"Unbanned by {interaction.user} ({interaction.user.id})")
    except discord.HTTPException as exc:
        await interaction.response.send_message(f"Discord could not remove the ban: {exc}", ephemeral=True)
        return
    delete_ban(guild.id, user.id)
    await interaction.response.send_message(f"Unbanned **{discord.utils.escape_markdown(str(user))}** from this server.", ephemeral=True)


@bot.tree.command(name="welcome-config", description="Configure the welcome embed and its channel links.")
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
@app_commands.describe(
    destination="Channel where join embeds are posted",
    dashboard="Optional Dashboard channel link",
    rules="Optional Rules channel link",
    announcements="Optional Announcements / Updates channel link",
    methods="Optional Methods channel link",
    tutorials="Optional Tutorials channel link",
    title="Embed title (optional)",
    description="Text above the channel links. Supports {member} and {server} (optional)",
    image_url="Large embed image URL (optional)",
    thumbnail_url="Small embed thumbnail URL (optional)",
    footer_text="Footer label (optional)",
    footer_icon_url="Small footer icon URL (optional)",
)
async def welcome_config(
    interaction: discord.Interaction,
    destination: discord.TextChannel,
    dashboard: discord.TextChannel | None = None,
    rules: discord.TextChannel | None = None,
    announcements: discord.TextChannel | None = None,
    methods: discord.TextChannel | None = None,
    tutorials: discord.TextChannel | None = None,
    title: app_commands.Range[str, 1, 256] | None = None,
    description: app_commands.Range[str, 1, 2000] | None = None,
    image_url: app_commands.Range[str, 1, 400] | None = None,
    thumbnail_url: app_commands.Range[str, 1, 400] | None = None,
    footer_text: app_commands.Range[str, 1, 2048] | None = None,
    footer_icon_url: app_commands.Range[str, 1, 400] | None = None,
):
    if not await require_guild_permission(interaction, "manage_guild"):
        return
    guild = interaction.guild
    me = guild.me if guild else None
    if not me or not destination.permissions_for(me).send_messages or not destination.permissions_for(me).embed_links:
        await interaction.response.send_message("I need Send Messages and Embed Links in the destination channel.", ephemeral=True)
        return
    for label, url in (("image", image_url), ("thumbnail", thumbnail_url), ("footer icon", footer_icon_url)):
        if url and not (url.startswith("https://") or url.startswith("http://")):
            await interaction.response.send_message(f"The {label} must be a valid http(s) image URL.", ephemeral=True)
            return

    settings = get_settings(guild.id)
    settings.update({
        "welcome_channel_id": str(destination.id),
        "dashboard_channel_id": str(dashboard.id) if dashboard else None,
        "rules_channel_id": str(rules.id) if rules else None,
        "announcements_channel_id": str(announcements.id) if announcements else None,
        "methods_channel_id": str(methods.id) if methods else None,
        "tutorials_channel_id": str(tutorials.id) if tutorials else None,
        "title": title,
        "description": description,
        "image_url": image_url,
        "thumbnail_url": thumbnail_url,
        "footer_text": footer_text,
        "footer_icon_url": footer_icon_url,
    })
    save_settings(guild.id, settings)
    await interaction.response.send_message(
        f"Welcome embed saved. Join messages will be posted in {destination.mention}. "
        "Optional channel links and image/footer settings are saved as provided.",
        ephemeral=True,
    )


bot.tree.add_command(app_commands.Command(
    name="welcomer",
    description="Configure the automatic welcome embed and its channel links.",
    callback=welcome_config.callback,
))


@bot.tree.command(name="welcome-disable", description="Stop sending automatic welcome embeds in this server.")
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def welcome_disable(interaction: discord.Interaction):
    if not await require_guild_permission(interaction, "manage_guild"):
        return
    settings = get_settings(interaction.guild.id)
    settings.pop("welcome_channel_id", None)
    save_settings(interaction.guild.id, settings)
    await interaction.response.send_message("Welcome messages disabled. Other welcome settings are retained.", ephemeral=True)


@bot.event
async def on_command_error(ctx: commands.Context, error: commands.CommandError) -> None:
    log.error("Prefix command error: %s", error)


def main() -> None:
    initialize_db()
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        if not os.getenv("RAILWAY_ENVIRONMENT"):
            raise RuntimeError("DISCORD_TOKEN environment variable is required")
        log.warning("DISCORD_TOKEN is not set; idling until it is added in Railway Variables and the service restarts")
        while not token:
            time.sleep(60)
            token = os.getenv("DISCORD_TOKEN")
    bot.run(token, log_handler=None)


if __name__ == "__main__":
    main()
