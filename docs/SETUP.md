# Setting up discord-github-sync

At the end of this walkthrough, one Discord feedback forum is linked to one or more GitHub repositories, and the service and the bot are running on one machine. Posts in the forum become GitHub issues, and activity on GitHub comes back to Discord.

You need:

- Python 3.13 or newer for the service (tested on 3.13 and 3.14)
- Node 20 or newer and pnpm for the bot
- the gh CLI
- a Discord account that can manage a server
- a GitHub account that can write to the repositories

The service and the bot must run on the same machine because the service listens on loopback only.

This guide covers each step in order. For every configuration key and its default, see [CONFIGURATION.md](CONFIGURATION.md).

## 1. Decide your names first

The same names appear in the service config, the bot config, and the Discord forum, and the three must agree. Choose them before you edit any file.

| Name | Where it appears | Rule |
| --- | --- | --- |
| Project key (for example `app-one`) | Service config `projects.<key>`, bot config `products.<key>`, and the `project:<key>` label on a shared tracker | Must match exactly in the service and the bot. Short lowercase words joined by hyphens are safest. |
| Display name (for example App One) | `name` in the service config `projects` and `name` in the bot config `products` | Shown at the start of every Discord message. |
| Forum tag name (for example App One) | The tag created on the forum, and `tag` in the bot config `products` | Must match the forum tag exactly, including case. |
| Category tag names (for example Bug and Feature Request) | Created on the forum, and the keys of `categoryTags` in the bot config | Each maps to `bug_report` or `feature_request`. |
| Family name | The key under `families` in the bot config | Any label you like for one forum. |

## 2. GitHub

1. Install gh and sign in as the account that will own the filed issues:

   ```sh
   gh auth login
   ```

   Everything the service files appears as this account. For a public project, use a dedicated machine account.

2. Under a service manager, the gh sign-in belongs to the user who ran it. Either run the service as that user, or set the `GH_TOKEN` environment variable for the service. A classic token needs the `repo` scope. A fine-grained token needs read and write on Issues and Pull requests, plus read on Metadata, for each repository you list.

3. Confirm access:

   ```sh
   gh issue list --repo octocat/app-one --limit 1
   gh pr list --repo octocat/app-one --limit 1
   ```

   Both commands must succeed for every tracker repository and every `extra_pr_repos` entry.

4. Check that Issues are enabled on each tracker repository (Settings, General, Features).

5. The service creates the labels it needs the first time it files an issue: the category label `bug` or `enhancement`, `source:discord|<member>`, and `project:<key>` on a shared tracker. It never changes a label that already exists, so your own label colors and descriptions stay as they are. For issues opened directly on GitHub, the `bug` and `enhancement` labels decide the Discord category. An unlabeled issue waits an hour and is then categorized by keywords in its title.

6. If several projects file into one repository, give each its own project key in the service config with the same `tracker` value. Issues created by the service carry a `project:<key>` label. When you open an issue by hand on a shared tracker, add the matching `project:<key>` label. Without one, the issue is assigned to the first project listed for that tracker.

## 3. Discord

1. In Discord, open User Settings and then Advanced. Turn on Developer Mode, which adds Copy ID to right-click menus.

2. In the [Discord Developer Portal](https://discord.com/developers/applications), create an application, open its Bot page, and create a token. Copy it once into the bot's `.env` file as `DISCORD_BOT_TOKEN`. Never commit it. If it leaks, reset it on the same page.

3. On the same Bot page, under Privileged Gateway Intents, turn on Message Content Intent. The bot cannot read post text without it.

4. Invite the bot. Open OAuth2, URL Generator, select the `bot` scope, and then select these permissions:

   - View Channels
   - Send Messages
   - Send Messages in Threads
   - Create Public Threads
   - Manage Threads
   - Add Reactions
   - Read Message History

   Permission names vary slightly between Discord versions. On a forum channel, Create Posts is the permission that lets the bot start the threads it opens for issues and pull requests that begin on GitHub. Open the generated URL and add the bot to your server.

5. Create a forum channel for feedback (Create Channel, type Forum). If the channel is private, give the bot's role View Channel and the permissions above on that channel.

6. In the forum's settings, open Tags and add:

   - your category tags (for example Bug and Feature Request)
   - one tag per project (for example App One and App Two)
   - a tag named exactly `Pull Request`, if you want pull request threads marked

   You can also turn on Require tag so members cannot post without a tag. Leaving it off also works, because the bot asks for missing tags itself with buttons and a menu.

7. Right-click the forum channel and choose Copy Channel ID. This value is `feedbackForumId` in the bot config.

8. One bot can serve several forums, in one server or several. Add one family per forum in the bot config, and invite the bot to each server.

## 4. Configure and start the service

1. In `service/`, copy the example config:

   ```sh
   cp config.example.json config.json
   ```

2. Edit `owner_login` (your GitHub login) and `projects`. A minimal setup for one project looks like this:

   ```json
   {
     "owner_login": "octocat",
     "projects": {
       "app-one": {
         "name": "App One",
         "tracker": "octocat/app-one"
       }
     }
   }
   ```

   Relative paths in the config, including hook commands and `state_path`, resolve from the folder the service is started in.

3. Start the service from the `service/` folder:

   ```sh
   python -m syncsvc --config config.json
   ```

4. Watch the log. You should see:

   ```text
   listening on http://127.0.0.1:8787/v1
   ```

   For each tracker, a line like `baselined N open issue(s) on <repo> without announcing`, and for each mirrored repository, `baselined N existing pull request(s)`.

5. Check that the service answers:

   ```sh
   curl http://127.0.0.1:8787/v1/health
   ```

   The response is `{"ok": true}`.

On its first start, the service records everything that already exists on GitHub as known and does not announce any of it to Discord. Open test issues only after the baseline lines appear.

## 5. Configure and start the bot

1. In `bot/`, copy the example files:

   ```sh
   cp config.example.json config.json
   cp .env.example .env
   ```

2. In `.env`, set `DISCORD_BOT_TOKEN` to the token from section 3. `SERVICE_URL` must point at the service. The default is correct when both run on one machine.

3. Edit `config.json` with the forum ID, the category tag names, and the products. This example has one family and two products:

   ```json
   {
     "families": {
       "main": {
         "feedbackForumId": "123456789012345678",
         "categoryTags": {
           "Bug": "bug_report",
           "Feature Request": "feature_request"
         },
         "products": {
           "app-one": { "name": "App One", "tag": "App One" },
           "app-two": { "name": "App Two", "tag": "App Two" }
         }
       }
     }
   }
   ```

   Every product key needs a matching entry under `projects` in the service config. For this example, add `app-two` to the service config next to `app-one` and restart the service.

4. Install dependencies and start the bot:

   ```sh
   pnpm install
   pnpm start
   ```

5. Watch the log. You should see `Signed in as <bot name>` and then `catch-up for <forum name>: N thread(s) to look at`. If the process exits with a message about config, the message names the missing key.

## 6. How the three configs line up

For one project, these values connect the service, the bot, and Discord:

| Place | Key | Value |
| --- | --- | --- |
| Service config | `projects` | the project key `app-one`, with `tracker` set to your repository |
| Bot config | `products` | the same project key, with `tag` set to `App One` |
| Discord forum | Tag | `App One` |

If the key differs between the service and the bot, filing fails with an "unknown project" error in the bot log. If the tag name differs between the bot config and the forum, the bot cannot see the project tag and keeps asking for it.

## 7. Common mistakes

| Symptom | Cause | Fix |
| --- | --- | --- |
| The bot asks for the project every time, even after the post is tagged. | The product `tag` does not match the forum tag name exactly (case or spaces). | Copy the tag name from the forum settings into `tag` in the bot config and restart the bot. |
| The bot log shows filing failed with unknown project. | The product key in the bot config has no matching key under `projects` in the service config. | Use the same key in both configs and restart whichever one you changed. |
| Nothing happens when a post is created. | The forum ID is wrong, the bot cannot view the forum, or Message Content Intent is off and the bot sees empty posts. | Copy the channel ID again, check the bot's permissions on the forum, and turn on Message Content Intent on the Bot page. |
| Tag picker buttons do nothing. | The bot lacks Manage Threads, or someone other than the post's author clicked. | Give the bot Manage Threads on the forum. Only the post's author can use the buttons. |
| Issues file, but nothing returns to Discord. | The bot is not polling the service successfully. | Check `SERVICE_URL` and look for `update poll failed` in the bot log. |
| gh errors appear in the service log under a service manager. | The manager runs as a user that never ran `gh auth login`. | Set `GH_TOKEN` for the service, or run it as the user who signed in. |
| The service refuses to start with a host error. | The host in the config is not loopback. | Leave the host at `127.0.0.1`. |

## Next steps

Follow [TESTING.md](TESTING.md) to prove the link works end to end, and then read [OPERATIONS.md](OPERATIONS.md) for running it long term.
