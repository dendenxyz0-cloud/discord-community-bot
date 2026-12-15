# Discord Community Bot

A persistent Discord bot with administrator-only slash commands for message cleanup and bulk role assignment, join autoroles, and configurable welcome embeds. It is designed to run as a Railway worker service.

## Commands

- `/purge amount` — after a confirmation button, deletes up to 1–500 recent messages from the current channel. This is irreversible. Discord's normal rate limits apply; very old messages may be deleted individually.
- `/autorole role` — set the role for future joins. Run `/autorole` with no role to disable it.
- `/massrole role` — previews the number of eligible current human members and requires the initiating administrator to confirm. It excludes bots and members who already have the role. Discord rate limits are respected; it is not an instant/bypass operation.
- `/welcome-config destination ...` — choose a welcome destination and optional Dashboard, Rules, Announcements / Updates, Methods, and Tutorials channels. Optional settings include embed title/description, large image, small thumbnail, footer text, and footer icon URL. Description supports `{member}` and `{server}`.
- `/welcome-disable` — stop new welcome embeds without clearing the saved layout.

Role changes additionally require the bot's highest role to be above the target role. Bulk moderation commands are protected by runtime Administrator checks and a confirmation prompt. Do not grant the bot Administrator unless you specifically need that; grant only the listed permissions.

## 1. Create the Discord application and bot

1. In the Discord Developer Portal, create an application and add a Bot user.
2. Copy the bot token into a secret named `DISCORD_TOKEN`. Never commit or paste the token into source code.
3. In **Bot → Privileged Gateway Intents**, enable **Server Members Intent**. The bot needs this to apply join autoroles, welcome new members, and enumerate members for `/massrole`.
4. Invite the bot with scopes `bot` and `applications.commands`. Grant these permissions: View Channels, Send Messages, Embed Links, Read Message History, Manage Messages, and Manage Roles. Avoid Administrator.
5. Place the bot's server role above every role it should assign, but below administrator-owned roles.

## 2. Deploy from GitHub to Railway

1. Create a Railway project, choose **Deploy from GitHub Repo**, and select this repository. Railway should detect `railway.json`/`requirements.txt`; the start command is `python bot.py`.
2. In the Railway service's **Variables**, add `DISCORD_TOKEN` with the bot token.
3. Add a persistent Railway Volume mounted at `/data`, and set `DATABASE_PATH=/data/bot.db`. Without a volume, configuration may be lost when the service is recreated.
4. Ensure the service is a continuously running worker (not a one-off job), then deploy. Railway's plan/usage and sleep policy determine actual 24/7 availability.
5. Check deployment logs for “Synced … global application commands” and “Logged in as …”. Global slash command propagation can take a short while.
6. In the Discord server, run `/welcome-config` and `/autorole` to configure behavior.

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
