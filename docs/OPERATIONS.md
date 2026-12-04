# Operations

## Running it

The kit runs as two long-lived processes, the sync service and the Discord bot. Start the service first, then the bot.

Sample systemd units are in `examples/systemd`: `sync-service.service` and `sync-bot.service`. Both run as an unprivileged user with `NoNewPrivileges` set, and the state directory is the only path they can write. The bot unit reads its environment from an env file, so the token never appears in the unit itself.

Back up the two state files, the service's `state.json` and the bot's `data/bot-state.json`. If the service state is lost, the service forgets which threads map to which issues. If the bot state is lost, the bot asks again about tags on threads that were never filed.

To check that the service is up, send `GET /v1/health`. A healthy service returns `{"ok": true}`.

To run the tests, use `python -m unittest discover -s tests` in `service`, and `pnpm test` in `bot` and in `announcer`. CI runs all three suites.

## Rolling out safely

Try the kit against a test Discord server and a scratch GitHub repository before you point it at your live ones.

The first scan of a repository's issues, pull requests, or comments records what already exists and announces nothing. To bring an older issue into Discord, stop the service and delete that issue's entry from the `github_announced` map in the state file. Entries recorded by the first scan carry `"baseline": true`. Then start the service again, and the next reconcile scan announces the issue.

Keep the screen hook required on any public forum.

Set the bot's `FILING_DELAY_MS` to a few seconds only while testing.

## Security notes

The service has no login. It listens only on loopback and rejects connections from other hosts. Never publish its port or put a proxy in front of it, because anything that can reach the service can file issues as your `gh` account.

The `gh` token needs issue and pull request access on the listed repositories. Use a dedicated machine account, or a fine-grained token limited to those repositories.

Text written by community members is untrusted. Mentions in it are neutralized before it reaches GitHub, and a screen hook can reject it. Model hooks should handle that text as data: run them without tools, and keep their output to the JSON shapes in `docs/CONFIGURATION.md`. The service validates hook output and ignores anything outside that contract.

Never commit `config.json`, `.env`, state files, or webhook URLs. The repository `.gitignore` already excludes them.

Every message the bot sends disables all mentions, so the bot cannot ping anyone. The announcer can ping one configured role.

## Troubleshooting

- Nothing is filed and the bot posts no tags prompt: the forum id in the config does not match the forum, or the bot lacks permission to view or send messages in it.
- The tag prompt appears but picking a tag does nothing: the bot lacks Manage Threads, or someone other than the post's author clicked the picker.
- Issues are not created: run `gh auth status` as the account the service runs under, and look in the service log for the `gh` error text.
- Updates never show in Discord: look in the bot's log for "update poll failed", confirm `SERVICE_URL`, and check that `GET /v1/updates` returns a list.
- The same update appears twice: delivery is at-least-once, and a crash between posting an update and acknowledging it causes a repeat.
- A GitHub comment never appears: its pull request or issue has no thread yet. The service holds the comment for up to 24 hours waiting for one.
- A hook seems ignored: a failing duplicate or synthesize hook falls back to defaults, and the service log records the failure. Only the screen hook can block filing.

## Extending it

The service can remind threads that are waiting on more detail. Send `POST /v1/issues/nudge` with `thread_url`, `last_activity_at` (the ISO 8601 time of the thread's latest message), and an optional `message`. The service queues a reminder only when `last_activity_at` is older than `needs_info_seconds` and the thread has not already been nudged for that activity. The bot's service client exposes this as `nudge(threadUrl, lastActivityAt, message)`. The kit ships no scheduler for nudges, so your own code has to decide which threads to nudge and make the call.

Moderation, enrollment flows, and other Discord features are outside the kit. The bot is small, so add them beside the intake code in `bot/src`.

A different chat platform can reuse the service unchanged. Its client only needs to implement the bot's side of the HTTP API: file, link, context, updates, and ack. Set `source_platform` to control the label text.
