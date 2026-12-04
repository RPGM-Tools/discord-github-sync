# Architecture

discord-github-sync turns posts in Discord feedback forums into GitHub issues and mirrors GitHub activity back into the matching Discord threads. It has four parts: a bot that talks to Discord, a service that talks to GitHub, optional hooks the service runs, and a separate release announcer.

```text
  +---------+   posts, replies, tags     +-------+
  | Discord | <------------------------> |  Bot  |
  +---------+                            +-------+
                                           |   ^
             POST /v1/issues, /link,       |   |  GET /v1/updates (poll)
             /context, /nudge, /prs/link   |   |  POST /v1/updates/ack
                                           v   |
                                         +---------+   JSON on stdin/stdout   +-------+
                                         | Service | <----------------------> | Hooks |
                                         +---------+                          +-------+
                                              ^
                                              | gh CLI
                                              v
                                         +--------+
                                         | GitHub |
                                         +--------+

  +--------+   releases (GitHub API)   +-----------+   webhook   +---------------+
  | GitHub | ------------------------> | Announcer | ----------> | Discord forum |
  +--------+                           +-----------+             +---------------+
```

## Components

### Bot

The bot (Node, discord.js) is the only part that talks to Discord. It watches the configured feedback forums and asks for missing tags. A new post waits FILING_DELAY_MS (default 300000 ms) before it is filed, so the member can finish editing. The bot then sends the thread to the service, relays later replies as context, and polls the service every POLL_INTERVAL_MS (default 120000 ms) for updates to show in Discord.

The bot keeps a small state file, written atomically. It records which threads are filed, which threads were already asked about tags, and the last message relayed per thread.

### Service

The service (Python, standard library only) is the only part that talks to GitHub, and it does so through the gh CLI. It listens on loopback only, and the config accepts no other host. Its routes are:

- `POST /v1/issues` files a thread.
- `POST /v1/issues/link` attaches an existing issue to a thread.
- `POST /v1/issues/context` queues follow-up messages.
- `POST /v1/issues/nudge` queues a needs-more-detail reminder.
- `POST /v1/prs/link` attaches a pull request to a thread.
- `POST /v1/updates/ack` acknowledges a handled update.
- `GET /v1/updates` returns queued updates.
- `GET /v1/health` reports health.

All service state lives in one JSON file, written atomically under a single lock. Network calls happen outside the lock.

### Hooks

Hooks are five optional commands the service runs: screen, synthesize, duplicate, announce, and closeout. Each one gets JSON on stdin and prints JSON on stdout. A failing hook does not stop the service. If the duplicate hook breaks, the service falls back to the lexical rule. If the screen hook breaks, filing is blocked only when that hook is configured as required.

### Announcer

The announcer is a Node script that runs independently of the bot and the service. It reads a list of repositories, asks the GitHub API for their releases, posts new stable releases to a Discord forum through a webhook, and records what it announced. The first run for a repository records the existing releases as a baseline and posts nothing.

## The update queue

The service never calls the bot. It appends updates to a queue in its state file, and the bot fetches them with `GET /v1/updates`. The bot acknowledges each update with `POST /v1/updates/ack` only after it has handled it. If the bot is down or a Discord call fails, the update stays queued and the bot retries it on the next poll.

Delivery is at least once, so a handler can run twice for the same update after a crash. A new handler has to cope with that repeat. Unknown update types are acknowledged so they cannot block the queue. The current types are `github_issue_announce`, `close_out`, `needs_info_nudge`, `github_comment`, `github_pr_open`, and `github_pr_state`.

## Filing a thread

`POST /v1/issues` runs these steps in order:

1. Validate the body. `thread_url` must be https, and `author` cannot contain control characters or a pipe.
2. Run the screen hook.
3. If this thread was already filed, return its existing issues. The service checks its own records and also searches issue bodies for the thread URL.
4. Run the synthesize hook, or the plain default. The default makes one report from the thread text and flags a thread with no usable text as junk.
5. Compare each report against open issues. The service builds a shortlist of 8 by word overlap, then asks the duplicate hook, or falls back to a lexical verdict.
6. Post an addendum as a comment on the existing issue. Anything else becomes a new issue labeled with the category, the project, and `source:<platform>|<author>`.
7. Record the issue under the thread.

A thread can map to several issues, so the service stores them as a list.

## Background scans

The service runs two background threads.

The reconcile loop runs every `reconcile_scan_seconds` (default 900). It announces native GitHub issues that have no thread yet and checks linked issues for closure. An issue opened natively on GitHub waits `unlabeled_grace_seconds` (default 3600) for a label, and after that the service guesses the category from keywords.

The mirror loop runs every `mirror_scan_seconds` (default 180). It scans pull requests first, then comments, reviews, and review comments. A comment that arrives before its pull request has a thread is held and retried for up to `mirror_defer_seconds` (default 24 hours). A pull request opened by a bot or by `owner_login` gets a thread only when a linked issue already has one.

The first scan of any repository or feed records a baseline and announces nothing, so turning the kit on does not flood the forum with old activity.

## Loop breakers

Follow-up comments the service posts start with a marker (default `Community thread follow-up:`), and comments by bot accounts are skipped. Together these keep anything mirrored from Discord from being mirrored back. Mentions in member text are neutralized before the text reaches GitHub.

## Hooks report, code decides

Hooks report what they saw, and code applies the thresholds:

- `min_pick_probability`: 0.70
- `min_overlap`: 2.5
- `addendum_min_probability`: 0.85
- `lexical_flag_score`: 0.55

A model never decides to close, label, or ping.

## Shared tracker

Several projects can file into one repository. Each project gets a `project:<key>` label so its issues can be told apart.
