# Discord Community Bot

A persistent Discord bot with permission-checked moderation commands, join autoroles, and configurable welcome embeds. It is designed to run as a Railway worker service.

## Commands

- `/purge amount` — after a confirmation button, deletes up to 1–500 recent messages from the current channel. This is irreversible. Discord's normal rate limits apply; very old messages may be deleted individually.
- `/autorole role` — set the role for future joins. Run `/autorole` with no role to disable it.
- `/massrole role` — previews the number of eligible current human members and requires the initiating administrator to confirm. It excludes bots and members who already have the role. Discord rate limits are respected; it is not an instant/bypass operation.
- `/mute member duration` — native Discord timeout for 1, 3, 7, 15, or 30 days. Discord caps a single timeout at 28 days, so the bot renews the timeout near the end for a selected 30-day mute; the service must be online then.
- `/unmute member` — clear the timeout and its scheduled expiry.
- `/ban user duration` — confirm and ban an account from this server for 1, 3, 7, 15, or 30 days, or permanently. Timed bans are automatically lifted by the running bot.
- `/unban user` — remove a server ban and cancel its scheduled automatic unban.
- `/ticket destination color message [notify_role]` — post a persistent support panel. The button creates one private channel per member, visible to the ticket creator and staff roles with Administrator or Manage Channels. The creator can close their own ticket; admins/channel managers can claim or close any ticket. **Close deletes the ticket channel immediately.** The optional notification role is pinged inside new tickets.
- `/embed message color [clickable_link] [link_url] [big_thumbnail] [footer] [footer_thumbnail] [small_thumbnail]` — send a configurable embed in the current channel. Colors use six-digit hex (for example `#5865F2`); the big image, footer icon, and small thumbnail URLs are optional. When `clickable_link` is enabled, the embed gets an “Open link” title that points to `link_url` (Discord does not make the entire embed clickable).
- `/welcome-config destination ...` — choose a welcome destination and optional Dashboard, Rules, Announcements / Updates, Methods, and Tutorials channels. Join embeds automatically use the new member's avatar as the thumbnail and include a dark violet decorative banner at the bottom; a configured `image_url` replaces that banner, while `thumbnail_url` overrides the avatar thumbnail. The welcome shows the joining member, live member number, and `Invited by @user` when a single invite-use change can be matched. Custom descriptions get a member-count line automatically unless they include `{member_count}` themselves. Description supports `{member}`, `{server}`, and `{member_count}`.
- `/welcomer` — alias for `/welcome-config` with the same embed settings.
- `/welcome-disable` — stop new welcome embeds without clearing the saved layout.

On startup, commands sync globally and directly to every server the bot has joined, so the guild-scoped entries appear without waiting for global propagation. No `DISCORD_GUILD_ID` variable is required. User-targeting moderation replies use Discord's clickable member mention rather than displaying a raw ID.

Role changes additionally require the bot's highest role to be above the target role. Purge, massrole, and ban actions require confirmation; other moderation commands check the corresponding moderator permission at runtime. Ticket panels and embed publishing require Manage Server; private ticket creation additionally requires Manage Channels. The bot also needs Manage Channels, View Channels, Send Messages, and Embed Links for ticket handling. Welcome inviter attribution requires Manage Server so the bot can read invite usage; vanity invites, unavailable invite data, or multiple simultaneous invite changes show `Unknown`. A ticket notification role should be mentionable (otherwise the bot needs Mention @everyone). Discord bans are server-specific: the bot cannot IP-ban a device or ban other Discord accounts on it. Do not grant the bot Administrator; grant only the listed permissions.

## 1. Create the Discord application and bot

1. In the Discord Developer Portal, create an application and add a Bot user.
2. Copy the bot token into a secret named `DISCORD_TOKEN`. Never commit or paste the token into source code.
3. In **Bot → Privileged Gateway Intents**, enable **Server Members Intent**. The bot needs this to apply join autoroles, welcome new members, and enumerate members for `/massrole`.
4. Invite the bot with scopes `bot` and `applications.commands`. Grant these permissions: View Channels, Send Messages, Embed Links, Read Message History, Manage Messages, Manage Roles, Manage Channels, Manage Server, Moderate Members, and Ban Members. Avoid Administrator. Grant Mention @everyone only if you need to ping a non-mentionable ticket notification role.
5. Place the bot's server role above every role it should assign, but below administrator-owned roles.

## 2. Deploy from GitHub to Railway

1. Create a Railway project, choose **Deploy from GitHub Repo**, and select this repository. Railway should detect `railway.json`/`requirements.txt`; the start command is `python bot.py`.
2. In the Railway service's **Variables**, add `DISCORD_TOKEN` with the bot token.
3. Add a persistent Railway Volume mounted at `/data`, and set `DATABASE_PATH=/data/bot.db`. Without a volume, configuration may be lost when the service is recreated.
4. Ensure the service is a continuously running worker (not a one-off job), then deploy. Free Trial provides a one-time credit grant for a limited period; Railway may stop deployments when the trial ends or credits run out. The Free plan may sleep, so neither is a 24/7 uptime guarantee.

If the first deployment starts before `DISCORD_TOKEN` is set, the worker idles instead of crash-looping; add the secret in the Railway service's Variables and allow Railway to restart/redeploy it.
5. Check deployment logs for “Synced … global application commands” and “Logged in as …”. Global slash command propagation can take a short while.
6. In the Discord server, run `/welcomer` (or `/welcome-config`) and `/autorole` to configure behavior. Use `/ticket` to post the support panel and `/embed` to send a styled embed.

Railway authorization and deployment require the account owner's own approval. Do not share login codes or bot tokens in chat; enter them only in Railway's/Discord's official secret fields.

## Local development

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
export DISCORD_TOKEN='your-token'
python bot.py
```

Configuration is stored in SQLite at `DATABASE_PATH` (default `data/bot.db`). Back up the database before moving deployments if you need to preserve server settings.
