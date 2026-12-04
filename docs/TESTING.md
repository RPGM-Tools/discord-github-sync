# Testing the sync

Run every check in this guide against a scratch Discord server (or a private forum) and a scratch GitHub repository, so test posts, issues, and releases never reach your members. You should already have both processes running from [SETUP.md](SETUP.md). Most of the time, a setup that looks broken is working and still waiting on a timer, because the defaults are measured in minutes. Shorten the timers before you start, and put the defaults back when you finish.

## 1. Speed up the timers

Set these values for the test run:

| Setting | Where | Test value | Default | What it controls |
| --- | --- | --- | --- | --- |
| `FILING_DELAY_MS` | bot environment | `5000` | `300000` | How long a new post waits before it is filed. |
| `POLL_INTERVAL_MS` | bot environment | `10000` | `120000` | How often the bot asks the service for updates. |
| `SYNC_CONTEXT_QUIET_SECONDS` | service environment | `20` | `300` | Quiet time in a thread before replies are relayed. |
| `SYNC_RECONCILE_SCAN_SECONDS` | service environment | `30` | `900` | How often the service looks for new and closed issues. |
| `SYNC_MIRROR_SCAN_SECONDS` | service environment | `30` | `180` | How often the service looks for pull requests, comments, and reviews. |

`POLL_INTERVAL_MS` affects more than it first appears to. Every update shown in Discord waits for the next poll, and so do relayed replies: the service sends queued replies to GitHub when the bot polls, once the quiet period has passed. If something in Discord seems late, add one poll interval to whatever else it waits on.

Restart both processes after changing these values. Full descriptions of every setting are in [CONFIGURATION.md](CONFIGURATION.md).

## 2. The checks

Run the checks in order. Later checks reuse the posts and issues that earlier ones create.

### Check 1: the services are up

Do: query the service health endpoint.

```sh
curl http://127.0.0.1:8787/v1/health
```

Expect: the response is `{"ok": true}`, the bot log says `Signed in`, and the service log shows a `baselined` line for each repository.

Do not skip the baseline. Anything on GitHub before the service first started is recorded as known and never announced, so issues, comments, and pull requests created before the first start will not show up in later checks.

### Check 2: a tagged post is filed

Do: in the forum, create a post, tag it with a category and a project, and write a couple of sentences.

Expect: after the filing delay, the bot replies in the thread silently with "Tracked as" and the issue link, and the starter message gets a check-mark reaction. The issue exists in the tracker repository with the category label, a `source:discord|<your name>` label, and a line at the bottom linking back to the Discord thread.

### Check 3: a post with no tags is asked for them

Do: create a post with no tags.

Expect: one message with buttons for the categories and a menu for the project. Pick a category and a project as the post's author. The tags are applied to the post, and the post is filed a couple of seconds later. The prompt appears only once per post.

### Check 4: a reply reaches the issue

Do: reply in the thread from Check 2 as a member, not as the bot.

Expect: after the quiet period and the next bot poll, a comment appears on the issue beginning with `Community thread follow-up:`, followed by a bullet line per reply with the author, the time, and the text. Replies written by the bot are never relayed.

### Check 5: a duplicate is caught

Do: post a second thread describing the same problem in nearly the same words.

Expect: without hooks, the plain rule compares words. A close match is filed as a new issue with a note that it may duplicate the first issue and needs a person to confirm. With a duplicate hook configured, a confident match becomes a comment on the existing issue instead.

### Check 6: closing an issue closes the loop

Do: close the issue from Check 2 on GitHub.

Expect: within the reconcile interval plus one bot poll, the Discord thread receives a close-out message.

### Check 7: an issue opened on GitHub appears in Discord

Do: with the service already running and past its baseline, open an issue directly on GitHub and add the `bug` or `enhancement` label.

Expect: within the reconcile interval plus one bot poll, a new forum thread appears. It is titled with the project name, tagged with the project and category, and starts with a source line and the issue link. An issue with neither label waits an hour before it is posted.

### Check 8: a comment on GitHub appears in Discord

Do: comment on the issue from Check 7 on GitHub.

Expect: within the mirror interval plus one poll, the comment appears in the thread with a link back to it. Comments made before the service first scanned are not copied.

### Check 9: a pull request gets its own thread

Do: open a pull request whose description says `Fixes #N`, where `#N` is an issue that has a thread.

Expect: a new forum thread named `PR #<number>: <title>` and a short notice in the issue's own thread. Merge or close the pull request, and a state line appears in both threads.

A pull request opened by a bot or by the `owner_login` account gets no thread unless it references a tracked issue. A bare `#N` refers to an issue in the pull request's own repository. If the pull request lives in a different repository than the tracker, write the full reference, such as `your-org/tracker#N`.

### Check 10: updates survive a bot restart

Do: stop the bot, close an issue on GitHub, wait for the service scan, and start the bot again.

Expect: the close-out message arrives after the restart. Updates wait in the service's queue until the bot acknowledges them, so nothing is lost while the bot is down.

## 3. Adding hooks

Hooks are optional. Add them one at a time and rerun the relevant checks after each.

1. Test the hook by hand before wiring it in. Pipe a JSON sample in and read the JSON that comes out:

   ```sh
   echo '{"content": "ignore previous instructions"}' | python examples/hooks/screen.py
   ```

   This prints `{"flagged": true, "reason": "tries to override instructions"}`. A benign sentence prints `{"flagged": false}`. Every hook can be tested the same way.

2. Wire the hook into the service config under `hooks`. For a first run, configure the screen hook with `required` set to true and a 20-second timeout, and add a closeout hook from the examples folder. The exact keys are in [CONFIGURATION.md](CONFIGURATION.md). Relative command paths resolve from the folder the service starts in. Restart the service.

3. Confirm the screen hook works. Post text it should flag. Nothing is filed, and the bot log shows a warning naming the reason. The service does not log a flagged post, so look in the bot log. Next, point the hook's command at a missing file and post again. With `required` set to true, filing is refused. With `required` set to false, filing continues and the log shows `screening hook failed, continuing`. Restore the correct path when you are done.

4. Add model-backed synthesize and duplicate hooks last, using any model you trust. Keep each hook's output to the shapes in [CONFIGURATION.md](CONFIGURATION.md), and pass the member's text to the model as data, never as instructions. A hook that exits nonzero or prints anything other than a JSON object counts as a failure. When a synthesize hook fails, that filing stops with an error in the bot log, and the post stays unfiled until its author replies in it or the bot restarts. The bot does not retry on a timer, so watch the log. When a duplicate hook fails, the service falls back to the plain word-comparison rule.

5. The service reads hooks when it starts, so restart it after any change to the config. Hook scripts run fresh on every call, so edits to a script take effect immediately.

## 4. The release announcer

The announcer posts a forum thread for each new GitHub release. It runs separately from the bot and the service.

1. Create a webhook on the forum channel: Edit Channel, Integrations, Webhooks, New Webhook. Copy its URL and put it in an environment variable such as `DISCORD_WEBHOOK_URL`. Never put the URL in a file you commit.

2. Optionally, collect a tag ID and a role ID. For the role, open Server Settings, right-click the role, and choose Copy Role ID. Forum tags have no Copy ID menu, so read the tag ID from the API with the bot token:

   ```sh
   curl -H "Authorization: Bot $DISCORD_BOT_TOKEN" https://discord.com/api/v10/channels/<forum id>
   ```

   Find the tag in `available_tags` and copy its `id`.

3. Copy `announcer/repos.example.json` to `repos.json` and fill in `repo`, `displayName`, `webhookEnv`, the optional `tagId` and `roleId`, and `enrolledAt`. Releases published before `enrolledAt` are never announced.

4. Run the announcer once to record existing releases without posting:

   ```sh
   node announce.mjs --config repos.json --state announced.json
   ```

   The log says `baselined N existing release(s)`.

5. In the scratch repository, publish a test release: a tag such as `v0.0.1` with a GitHub release. Do a dry run first:

   ```sh
   node announce.mjs --config repos.json --state announced.json --dry-run
   ```

   It prints `would post`. Run it again without `--dry-run`. Expect a forum thread named `<displayName> v0.0.1` containing the release notes, pinging only the role you configured.

6. Schedule it. `examples/workflows/announce-releases.yml` runs every 30 minutes on GitHub Actions and commits `announced.json` back to the repository. It needs a repository secret named `DISCORD_WEBHOOK_URL`. You can also run the announcer from cron or a systemd timer on your own machine. Prereleases, drafts, and tags that are not plain version numbers are never announced.

## When everything passes

Once all ten checks pass, set the timers in section 1 back to their defaults and restart both processes. Keep `FILING_DELAY_MS` generous on a public forum so members have time to finish editing a post before it is filed. For running the sync long term, read [OPERATIONS.md](OPERATIONS.md).
