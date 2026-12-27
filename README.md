# CommunityBot

A Python Discord bot that sets up a general-purpose community in one server. The server owner or any member with Discord's **Administrator** permission can review and approve a setup. A role's name alone gives no access.

**Replacing channels permanently deletes their history.** The bot saves a change list and progress, with no message or attachment backup. Run the offline demo or try it in a test server first.

## Deploy from GitHub

Use a Python 3.11+ Discord bot deployment. Stop the old copy on KataBump before starting the same bot on a new host. Finish or pause any active job first. The private progress files stay on the previous host, so a fresh clone cannot resume those jobs on its own.

| Setting | Value |
| --- | --- |
| Public repository | `https://github.com/Zymart/CommunityBot.git` |
| Branch | `main` |
| Entry file | `main.py` |
| Start command, if required | `python main.py` |
| Dependencies | `requirements.txt` in the repository root |
| Private token variable | `BOT_TOKEN` or `DISCORD_TOKEN` |
| Server variable | `DISCORD_GUILD_ID` set to your numeric Discord server ID |

**Bot-Hosting.net** · [Open the prefilled GitHub deployment](https://bot-hosting.net/deploy?source=github&repo=Zymart/CommunityBot&branch=main&name=CommunityBot). Select Python, keep the default start command and verify the entry file is `main.py`. In [Environment](https://bot-hosting.net/docs/deployments/environment-variables), add the two variables above and mark the token **Secret**. For an existing deployment use [GitHub → Pull now](https://bot-hosting.net/docs/guides/clone-a-github-repository).

**Bothosting.dev** · Choose a Discord bot with the discord.py profile. In Variables, set `BOT_TOKEN`, `DISCORD_GUILD_ID` and `MAIN_FILE=main.py`. Follow the [GitHub deployment guide](https://bothosting.dev/hosting/docs/github-push-deployments/) to connect `Zymart/CommunityBot` on branch `main` in Deploy. For manual setup use `GIT_REPO=https://github.com/Zymart/CommunityBot.git`, `GIT_BRANCH=main` and `AUTO_UPDATE=1` to fetch changes on restart.

Set just one token variable. Host variables override the private local file. If both token variables are set in the same place, `DISCORD_TOKEN` takes priority. You can leave `.env` off the server when using host variables. Keep credentials off GitHub.

Start the deployment and wait for **Connected as** in the console. Try `/community preview` in the configured server as its owner or an administrator. Starting the bot alone never runs the rebuild.

## What gets created

| Category | Channels | Access |
| --- | --- | --- |
| Start Here | welcome, rules, announcements, events | Everyone can read. Staff can post. |
| Community | general, introductions, media, off-topic | Inherits server permissions |
| Get Involved | hobbies, projects, suggestions, help | Inherits server permissions |
| Voice Chat | Lounge, Study & Focus | Inherits server permissions |
| Staff | staff-chat, discord-updates, Staff Room | Administrators, the bot and the optional staff role |

The bot posts a welcome guide with working channel links, community rules and an events introduction. It gives eligible existing roles a `Community · ` prefix once, keeping their titles within Discord's 100-character limit. It leaves permissions, membership, role order, managed roles, @everyone and roles at or above its highest role alone.

## Run it

Use Python 3.11 or newer. From this folder run the following commands to install the dependencies and see an example without connecting to Discord.

```powershell
python -m pip install -r requirements.txt
python CommunityBot.py --demo
```

1. Create a dedicated bot in the [Discord Developer Portal](https://discord.com/developers/applications). Under **Installation**, configure **Guild Install** with `bot` and `applications.commands`. Use the installation link to add it to your server. No privileged intents or interactions endpoint are needed. The bot syncs its own guild command list on startup, so use a separate application from your existing bots.
2. Set the permissions below. In **Server Settings → Roles**, place the bot above the roles it should rename.
3. Enable Developer Mode under Discord's advanced settings. Right-click your server and copy its ID. Keep the bot token from the Developer Portal's **Bot** page private.
4. Double-click **Run CommunityBot.cmd** on Windows or run `python CommunityBot.py`. Enter the server ID and paste the bot token at the hidden local prompt. The bot also accepts `DISCORD_GUILD_ID` and `DISCORD_TOKEN` from the process environment. It never writes your token to its checkpoint.
5. Keep the terminal open. When it says connected, use **/community preview** as the server owner or an administrator. Review the attached change list and message text. To proceed, use **/community apply** and put the exact `REBUILD XXXXXXXX` phrase from your own preview in the confirmation field within ten minutes.

## Run on KataBump

1. Install the bot in your Discord server and set its permissions as described above. Keep just one copy of the bot running.
2. In an empty [KataBump server console](https://docs.katabump.com/faq/#can-i-use-git), run `git clone https://github.com/Zymart/CommunityBot.git .` including the final dot.
3. In **Startup**, select Python 3.11 or newer and set **PY FILE** to `app.py`. Keep the bot itself named `CommunityBot.py`. Keep `requirements.txt` at the server root so [KataBump can install dependencies](https://docs.katabump.com/guides/python/).
4. Use the host's file manager to create a [private .env file](https://docs.katabump.com/launch-your-bot/environment-variables/) next to `CommunityBot.py`. Replace both placeholders. Keep this file off GitHub.

```dotenv
DISCORD_GUILD_ID=your_numeric_server_id
DISCORD_TOKEN=your_bot_token
```

5. Start or restart the server. Once connected, use `/community preview` in Discord. Process environment variables take priority over the file.

If Python cannot import Discord or dotenv, the optional `app.py` launcher runs pip under the current Python interpreter and installs the packages from `requirements.txt` into `.communitybot-deps/`. It needs a writable project folder and access to wheels on the first install. It checks the imports again before starting the bot. Keep that cache on the host. You can still run `CommunityBot.py` directly when the dependencies are already installed.

The bot spaces setup requests by at least 0.30 seconds to leave room for other traffic under [KataBump's account limit](https://docs.katabump.com/faq/#api-rate-limits). Discord's own rate limits still apply.

## Commands

Only the person who requested a preview can confirm it. Starting a setup clears all other previews. The owner or any current administrator can check progress, pause, resume or abandon a paused job. The bot records the original approver and any different resuming operator in its audit reasons. A change of server ownership invalidates the job.

| Owner or administrator command | What it does |
| --- | --- |
| `/community preview` | Generates a fresh private plan and replaces your previous phrase. |
| `/community apply` | Starts the approved job in the background. A second copy cannot start in the same process. |
| `/community status` | Shows the current step, progress counts or reason for a pause. Works from a new channel after the original is gone. |
| `/community pause` | Stops before the next request. A request already waiting on Discord can finish. |
| `/community resume` | Continues a paused or interrupted job after rechecking its targets. |
| `/community discard` | Drops your preview or abandons a paused job. Completed changes remain. |

### Preview options

- **delete_old** defaults to true. Set it to false to keep the original channels and categories. Role renames and selected Community settings still apply. Each newly approved setup creates a fresh layout. Use resume for interrupted jobs.
- **enable_community** defaults to true. Discord Community uses the new rules and private updates channels, scans media from all members and requires at least verified email. Stricter verification stays in place. False skips activation on a regular server. An existing Community server stays enabled and uses the new Community channels.
- **staff** grants a selected existing role access to the private rooms and posting rights in Start Here. Leave it empty to limit those privileges to administrators and the bot.

### Permissions

Discord requires Administrator for a bot to switch on Community. You can enable Community yourself first, or skip activation with `enable_community:False`. Remove elevated permissions when setup is finished.

For a setup without Administrator, provide Manage Channels, Manage Roles, View Channels, Read Message History, Send Messages, Create Public Threads, Create Private Threads and Send Messages in Threads. Discord checks permissions even for channel overrides that deny posting. Provide Manage Server to configure existing Community settings or redirect affected system channels. View Audit Log helps recover a channel creation whose response was lost. Ensure channel overrides let the bot view and manage each channel you want to replace.

## Recovery and limits

- Only channels visible in the approved preview can be deleted. The bot needs room for all 22 new channels and categories before removing anything. It verifies replacements and Community settings, then checks old channel IDs, names, types and parents before deletion. Old categories go last. Avoid editing the server during setup.
- If affected, system messages move to general, safety alerts move to discord-updates and the previous AFK channel is cleared. Check onboarding, invite links, webhooks, scheduled events and integrations after replacement.
- Requests run sequentially. discord.py handles ordinary limits. For further recognized rate limits the bot waits for Discord's retry interval and retries. A permission denial, unknown block or failed validation pauses the job for review.
- Use one running instance. On Windows, approved plans and the current checkpoint live under `%LOCALAPPDATA%\CommunityBot\<server ID>\<bot ID>`. Keep these files private. Restart on the same machine and run `/community status` followed by `/community resume` when ready.
- Edit [layout.py](layout.py) to change channel names, topics, starter posts or the role naming rule. Keep internal channel keys stable. Restart the bot and request a fresh preview to use changes.

## Offline tests

```powershell
python -m unittest discover -s tests -v
```

Tests use the installed discord.py request builders with a simulated guild. No real credentials are needed.

See Discord's [bot installation guide](https://docs.discord.com/developers/quick-start/getting-started), [Community requirements](https://support.discord.com/hc/en-us/articles/360047132851-Enabling-Your-Community-Server), [guild settings](https://docs.discord.com/developers/resources/guild#modify-guild), [permission hierarchy](https://docs.discord.com/developers/topics/permissions#permission-hierarchy), [channel deletion rules](https://docs.discord.com/developers/resources/channel#deleteclose-channel) and [rate limits](https://docs.discord.com/developers/topics/rate-limits).
