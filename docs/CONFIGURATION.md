# Configuration

The kit has three parts to set up: the sync service, which files and mirrors GitHub issues, the Discord bot, which watches your feedback forums, and optional hooks that the service calls to screen, write, compare, and phrase text. A small release announcer runs separately.

## Service

The service reads `service/config.json`. Copy `service/config.example.json`, edit it, and start the service from the `service` folder:

```
python -m syncsvc --config config.json
```

The service runs `gh issue create`, `gh issue comment`, `gh api`, and similar commands, so the gh CLI must be installed and authenticated for every repository in the config. Labels for category (bug, enhancement), project, and source are created if they are missing. Source labels take the form `source:<platform>|<author>`.

| Key | Default | Meaning |
| --- | --- | --- |
| `host` | `"127.0.0.1"` | Listen address. It must be loopback, and any other address is rejected. |
| `port` | `8787` | Listen port. |
| `state_path` | `"state.json"` | Where the service keeps its state. |
| `source_platform` | `"discord"` | Platform name used in source labels. |
| `owner_login` | `""` | Your GitHub login. Pull requests by this account and by bots count as routine. |
| `marker` | `"Community thread follow-up:"` | Prefix on relayed comments. The service also uses it to break comment loops. |
| `context_quiet_seconds` | `300` | How long a thread must be quiet before its relayed replies become one comment. |
| `needs_info_seconds` | `604800` | Seven days. The nudge endpoint accepts a nudge only when a thread's last activity is at least this old. |
| `unlabeled_grace_seconds` | `3600` | How long a native GitHub issue waits for a label before its category is guessed. |
| `mirror_scan_seconds` | `180` | Seconds between pull request and comment scans. |
| `reconcile_scan_seconds` | `900` | Seconds between scans for new and closed issues. |
| `mirror_body_limit` | `6000` | Characters of an issue or comment body copied to Discord. |
| `mirror_seen_limit` | `6000` | Number of remembered comments. The list is pruned to half when it grows past this. |
| `mirror_defer_seconds` | `86400` | How long a comment is held while its pull request has no thread. |
| `pr_list_limit` | `40` | How many pull requests each scan reads per repository. |

These environment variables override their keys: `SYNC_PORT`, `SYNC_CONTEXT_QUIET_SECONDS`, `SYNC_NEEDS_INFO_SECONDS`, `SYNC_MIRROR_SCAN_SECONDS`, and `SYNC_RECONCILE_SCAN_SECONDS`.

### Projects

`projects` is required and needs at least one entry. Each key is a project key, and the bot config refers to projects by the same key. `name` is the display name used in Discord. `tracker` is the `owner/repo` where issues are filed. `extra_pr_repos` lists other repositories whose pull requests and comments are mirrored. The tracker is always mirrored. Two projects can share a tracker, and their issues are then told apart by a `project:<key>` label.

```json
{
  "projects": {
    "core": {
      "name": "Core Plugin",
      "tracker": "your-org/core",
      "extra_pr_repos": ["your-org/core-docs"]
    }
  }
}
```

### Judge

The `judge` thresholds are applied in code to whatever the duplicate hook reports.

| Key | Default |
| --- | --- |
| `shortlist` | `8` |
| `min_pick_probability` | `0.70` |
| `min_overlap` | `2.5` |
| `addendum_min_probability` | `0.85` |
| `lexical_flag_score` | `0.55` |

### Hooks

`hooks` maps a hook name to a command string or to an object with `command`, `required`, and `timeout`. A command string is split the way a shell would split it, and a list is used as is.

```json
{
  "hooks": {
    "screen": { "command": ["python", "../examples/hooks/screen.py"], "required": true, "timeout": 20 },
    "closeout": "python ../examples/hooks/closeout.py"
  }
}
```

## Bot

The bot reads `bot/config.json` (start from `bot/config.example.json`) and environment variables from `bot/.env`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `DISCORD_BOT_TOKEN` | none | Required. Never commit it. |
| `SERVICE_URL` | `http://127.0.0.1:8787` | Address of the sync service. |
| `CONFIG_FILE` | `./config.json` | Bot config path. |
| `STATE_FILE` | `./data/bot-state.json` | Bot state path. |
| `POLL_INTERVAL_MS` | `120000` | How often the bot asks the service for updates. |
| `FILING_DELAY_MS` | `300000` | How long a new post waits before it is filed. |

`config.json` holds `families`, an object keyed by a name you choose, and each family is one feedback forum. `feedbackForumId` is the forum channel id. `categoryTags` maps a forum tag name to `bug_report` or `feature_request`, and any other value fails validation. `products` maps a service project key to `{name, tag}`, where `tag` is the forum tag members pick for that project. Each product key must match a project key in the service config, and every forum tag named in the config must exist on the forum.

```json
{
  "families": {
    "main": {
      "display": "My Projects",
      "feedbackForumId": "123456789012345678",
      "categoryTags": { "Bug": "bug_report", "Idea": "feature_request" },
      "products": { "core": { "name": "Core Plugin", "tag": "Core" } }
    }
  }
}
```

If the forum has a tag named "Pull Request", the bot applies it to pull request threads. Without that tag, those threads go untagged.

To set up Discord, create a bot application and enable the Message Content intent. Invite the bot with permission to view channels, send messages, manage threads, add reactions, and read message history. Manage Threads is needed to apply tags and post in threads. The bot uses the Guilds, GuildMessages, and MessageContent gateway intents.

Threads the bot creates are never filed back to GitHub. Only a post's author or someone with Manage Threads can pick its tags. Announcements and mirrored comments are posted silently, with all mentions disabled.

## Hooks

A hook is any command that reads one JSON object on stdin and prints one JSON object on stdout. A nonzero exit or invalid output counts as a failure.

| Hook | Input | Output |
| --- | --- | --- |
| `screen` | `{"content": "..."}` | `{"flagged": bool, "reason": "..."}` |
| `synthesize` | `{thread_url, project, trigger, author, messages: [{author, content, timestamp}], title_hint}` | `{"reports": [{"title", "body", "category"}]}` or `{"junk": true, "reply": "..."}` |
| `duplicate` | `{title, body, candidates: [{number, title, excerpt, state}]}` | `{"pick", "probability", "overlap", "relation", "reason"}` |
| `announce` | the announcement update | `{"title", "body"}` |
| `closeout` | `{"issue": {number, url, state, stateReason, title, body, labels}}` | `{"message": "..."}` |

For a public forum, set `"required": true` on `screen` so that a failure blocks filing.

`synthesize` returns reports whose `category` is `bug` or `enhancement`, or declines the thread with `junk` and a reply. Without this hook, the thread becomes one report titled from the thread title.

`duplicate` returns `pick` as an issue number or null, `probability` from 0 to 1, `overlap` as a score of roughly 0 to 5, and `relation` as `duplicate`, `addendum`, or `separate`. The service applies the judge thresholds to these numbers.

`announce` can change only the text. Author and links are never rewritten.

`examples/hooks` has two working samples. `screen.py` matches phrases for prompt-steering text and credential-looking strings, which makes it a starting point rather than a classifier. `closeout.py` writes the closing message.

## Announcer

The announcer posts new releases to a forum webhook. It reads `announcer/repos.json` (start from `repos.example.json`).

| Field | Meaning |
| --- | --- |
| `repo` | `owner/name` |
| `displayName` | Name shown in the announcement. |
| `webhookEnv` | Name of the environment variable that holds the forum webhook URL. |
| `tagId` | Optional forum tag id. |
| `roleId` | Optional role to ping. |
| `enrolledAt` | Releases published before this are never announced. |

```
node announce.mjs --config repos.json --state announced.json [--dry-run]
```

Only stable tags such as `v1.2.3` or `1.2.3` are announced, and drafts and prereleases are skipped. Set `GITHUB_TOKEN` to avoid rate limits. `examples/workflows/announce-releases.yml` runs the announcer every 30 minutes on GitHub Actions and commits `announced.json` back to the repository.
