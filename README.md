# discord-github-sync

discord-github-sync keeps a Discord forum and your GitHub issues and pull requests in step. You bring your own Discord server, GitHub repositories, bot token, and, if you want one, any language model. Nothing in the kit depends on a particular host or vendor.

## Components

| Directory | What it is |
| --- | --- |
| `service/` | Python, standard library only, tested on 3.13 and 3.14. Runs as a small HTTP service on loopback and calls the `gh` CLI. |
| `bot/` | Node 20 or newer with discord.js 14. Talks to the service. |
| `announcer/` | Standalone Node script that posts new GitHub releases to a Discord forum through a webhook. |

## How it works

A member posts in the feedback forum and tags the post with a category, such as Bug or Feature Request, and a project. If a tag is missing, the bot asks for it with buttons and a menu. After a short quiet period the bot sends the post to the service, which files one or more GitHub issues, labels them, and links the Discord thread in the issue body. The bot then replies in the thread with the issue link.

Replies the member adds to the thread reach the issue as a single comment after a quiet period, so the maintainer gets the extra detail without anyone copying it over.

When a maintainer opens an issue directly on GitHub, the service picks it up after a one-hour grace period for labeling, and the bot opens a forum thread for it. Comments, reviews, and review comments on mirrored issues and pull requests appear in the matching thread. Each pull request gets its own thread named "PR #N: title". When a pull request references an issue that has a thread, that thread gets a short notice, and another one when the pull request merges or closes. When an issue closes, its thread gets a close-out message.

Before filing, the service compares the new report with open issues. A confident match becomes a comment on the existing issue, called an addendum. Weaker matches are filed as new issues with a note asking a person to confirm. The match thresholds live in code and in the service config, and no model sets them.

A screen hook can reject a post before anything is filed. If you mark the screen as required, a broken screen blocks filing instead of letting posts through. Member text is neutralized before it is copied to GitHub, with mentions broken so nobody is pinged. The service recognizes comments it wrote itself and skips them, so the two sides never echo each other.

## Hooks

Five optional command hooks let you plug in your own logic: screen, synthesize, duplicate, announce, and closeout. A hook is any command that reads one JSON object on stdin and prints one JSON object on stdout. With no hooks configured, each post becomes one issue as written, a plain word-overlap rule catches duplicates, and close-outs use built-in wording.

## Quick start

Install the `gh` CLI and authenticate it with access to the repositories you want to sync. Run these from the repository root.

```sh
# 1. Configure the service, then edit "projects" in config.json
cp service/config.example.json service/config.json

# 2. Start the service
cd service && python -m syncsvc --config config.json

# 3. In another shell, configure and start the bot
cd bot
cp config.example.json config.json
cp .env.example .env
pnpm install
pnpm start
```

## Limits

Unit tests cover the Python service and the bot's logic: 25 service tests against a fake GitHub, 16 bot tests against a fake Discord client, and 4 announcer tests. This repository has exercised the live Discord connection only through those fakes, so run the bot against a test server first.

Moderation, enrollment panels, and a stale-thread nudge scheduler are not included. The service exposes a nudge endpoint, and something else has to call it.

The service has no authentication of its own because it listens only on loopback. Do not expose it.

## Documentation

- [docs/SETUP.md](docs/SETUP.md): the ordered walkthrough from nothing to a running link
- [docs/TESTING.md](docs/TESTING.md): ten end-to-end checks, then hooks and the release announcer
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- [docs/CONFIGURATION.md](docs/CONFIGURATION.md)
- [docs/OPERATIONS.md](docs/OPERATIONS.md)

## License

MIT
