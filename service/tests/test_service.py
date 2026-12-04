import json
import os
import sys
import tempfile
import textwrap
import threading
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from syncsvc import config as cfg  # noqa: E402
from syncsvc import filing, gh, scans, text  # noqa: E402
from syncsvc.state import State  # noqa: E402


def iso(delta_seconds=0):
    return (datetime.now(timezone.utc) + timedelta(seconds=delta_seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeGitHub:
    """Just enough of the gh command to drive the service."""

    def __init__(self):
        self.issues = {}      # repo -> list of dicts
        self.prs = {}         # repo -> list of dicts
        self.comments = {}    # endpoint -> list of dicts
        self.reviews = {}
        self.labels = {}      # repo -> existing label names
        self.calls = []

    def add_issue(self, repo, title, body="", labels=(), state="OPEN", author="someone", created=None):
        number = len(self.issues.setdefault(repo, [])) + 1
        issue = {"number": number, "title": title, "body": body, "state": state, "stateReason": None,
                 "url": f"https://github.com/{repo}/issues/{number}", "createdAt": created or iso(-7200),
                 "author": {"login": author}, "labels": [{"name": name} for name in labels]}
        self.issues[repo].append(issue)
        return issue

    def __call__(self, args, input_text):
        self.calls.append(args)
        head = args[:2]
        opt = lambda flag: args[args.index(flag) + 1] if flag in args else None  # noqa: E731
        if head == ["label", "list"]:
            return json.dumps([{"name": name} for name in self.labels.get(opt("--repo"), [])])
        if head == ["label", "create"]:
            self.labels.setdefault(opt("--repo"), []).append(args[2])
            return ""
        if head == ["issue", "create"]:
            repo = opt("--repo")
            issue = self.add_issue(repo, opt("--title"), opt("--body"), opt("--label").split(","))
            return issue["url"] + "\n"
        if head == ["issue", "list"]:
            repo = opt("--repo")
            found = self.issues.get(repo, [])
            if opt("--state") == "open":
                found = [i for i in found if i["state"] == "OPEN"]
            search = opt("--search")
            if search:
                needle = search.split('"')[1]
                found = [i for i in found if needle in i["body"]]
            return json.dumps(found)
        if head == ["issue", "view"]:
            repo, number = opt("--repo"), int(args[2])
            return json.dumps(next(i for i in self.issues[repo] if i["number"] == number))
        if head in (["issue", "comment"], ["pr", "comment"], ["issue", "edit"]):
            return ""
        if head == ["pr", "list"]:
            return json.dumps(self.prs.get(opt("--repo"), []))
        if args[0] == "api":
            path = args[1].split("?")[0]
            if "/reviews" in path:
                return json.dumps(self.reviews.get(path, []))
            return json.dumps(self.comments.get(path, []))
        raise AssertionError(f"unexpected gh call: {args}")


def write_hook(directory, name, body):
    path = os.path.join(directory, name)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(textwrap.dedent(body))
    return f'"{sys.executable}" "{path}"'


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config = {**cfg.DEFAULTS, "judge": dict(cfg.DEFAULTS["judge"]), "owner_login": "owner", "hooks": {},
                       "projects": {"app": {"name": "App", "tracker": "org/app"}}}
        self.state = State(os.path.join(self.tmp.name, "state.json"))
        self.gh = FakeGitHub()
        gh.set_runner(self.gh)
        self.addCleanup(gh.set_runner, None)

    def payload(self, **extra):
        base = {"thread_url": "https://discord.com/channels/1/2/3", "project": "app", "trigger": "bug_report",
                "author": "reporter", "messages": [{"author": "reporter", "content": "The save button crashes the app."}]}
        base.update(extra)
        return base


class StateTests(Base):
    def test_threaded_writers_never_corrupt_the_file(self):
        def writer(n):
            for i in range(25):
                with self.state.edit() as data:
                    data["issues"][f"t{n}-{i}"] = []
        threads = [threading.Thread(target=writer, args=(n,)) for n in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        with open(self.state.path, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(len(data["issues"]), 150)

    def test_an_exception_skips_the_save(self):
        with self.assertRaises(RuntimeError):
            with self.state.edit() as data:
                data["issues"]["x"] = []
                raise RuntimeError("boom")
        self.assertNotIn("x", self.state.read()["issues"])


class TextTests(unittest.TestCase):
    def test_mentions_are_neutralized(self):
        self.assertEqual(text.neutralize_mentions("hi @bob and @a-b"), "hi `@bob` and `@a-b`")
        self.assertEqual(text.neutralize_mentions("mail me@example.com"), "mail me@example.com")

    def test_clean_body_strips_comments_and_caps(self):
        body = text.clean_body("a<!-- hidden -->b<details>x</details>" + "c" * 50, 10)
        self.assertTrue(body.startswith("abcccc"))
        self.assertIn("Shortened", body)

    def test_split_issue_url_rejects_other_urls(self):
        with self.assertRaises(ValueError):
            text.split_issue_url("https://example.com/x")


class FilingTests(Base):
    def test_existing_labels_are_left_alone(self):
        self.gh.labels["org/app"] = ["bug"]
        filing.file_issue(self.config, self.state, self.payload())
        created = [call[2] for call in self.gh.calls if call[:2] == ["label", "create"]]
        self.assertNotIn("bug", created)
        self.assertIn("source:discord|reporter", created)
        self.assertFalse(any("--force" in call for call in self.gh.calls))

    def test_files_once_and_records_the_thread(self):
        first = filing.file_issue(self.config, self.state, self.payload())
        self.assertEqual(len(first["issues"]), 1)
        issue = self.gh.issues["org/app"][0]
        self.assertIn("bug", [label["name"] for label in issue["labels"]])
        self.assertIn("source:discord|reporter", [label["name"] for label in issue["labels"]])
        self.assertIn("Source: https://discord.com/channels/1/2/3", issue["body"])
        second = filing.file_issue(self.config, self.state, self.payload())
        self.assertTrue(second["existing"])
        self.assertEqual(len(self.gh.issues["org/app"]), 1)

    def test_rejects_a_bad_author_and_unknown_project(self):
        with self.assertRaises(ValueError):
            filing.file_issue(self.config, self.state, self.payload(author="a|b"))
        with self.assertRaises(ValueError):
            filing.file_issue(self.config, self.state, self.payload(project="nope"))

    def test_required_screen_hook_fails_closed(self):
        self.config["hooks"]["screen"] = {"command": f'"{sys.executable}" -c "import sys; sys.exit(3)"', "required": True}
        result = filing.file_issue(self.config, self.state, self.payload())
        self.assertTrue(result["blocked"])
        self.assertEqual(self.gh.issues, {})

    def test_optional_screen_hook_failure_continues(self):
        self.config["hooks"]["screen"] = {"command": f'"{sys.executable}" -c "import sys; sys.exit(3)"'}
        self.assertIn("issues", filing.file_issue(self.config, self.state, self.payload()))

    def test_flagged_content_is_blocked(self):
        self.config["hooks"]["screen"] = {"command": write_hook(self.tmp.name, "s.py", "import json,sys\njson.load(sys.stdin)\nprint(json.dumps({'flagged': True, 'reason': 'injection'}))\n")}
        result = filing.file_issue(self.config, self.state, self.payload())
        self.assertEqual(result, {"blocked": True, "reason": "injection"})

    def test_split_report_tracks_every_issue(self):
        hook = write_hook(self.tmp.name, "syn.py", """
            import json, sys
            json.load(sys.stdin)
            print(json.dumps({"reports": [{"title": "One", "body": "first"}, {"title": "Two", "body": "second"}]}))
        """)
        self.config["hooks"]["synthesize"] = {"command": hook}
        result = filing.file_issue(self.config, self.state, self.payload())
        self.assertEqual(len(result["issues"]), 2)
        self.assertEqual(len(self.state.read()["issues"]["https://discord.com/channels/1/2/3"]), 2)

    def test_lexical_duplicate_is_flagged_not_merged(self):
        self.gh.add_issue("org/app", "Save button crashes the app", "The save button crashes the app every time")
        filing.file_issue(self.config, self.state, self.payload())
        new = self.gh.issues["org/app"][-1]
        self.assertIn("Possibly a duplicate of #1", new["body"])
        self.assertEqual(len(self.gh.issues["org/app"]), 2)

    def test_model_addendum_merges_only_above_the_bar(self):
        self.gh.add_issue("org/app", "Save button crashes the app", "details")
        hook = write_hook(self.tmp.name, "dup.py", """
            import json, sys
            json.load(sys.stdin)
            print(json.dumps({"pick": 1, "probability": 0.9, "overlap": 3, "relation": "addendum"}))
        """)
        self.config["hooks"]["duplicate"] = {"command": hook}
        result = filing.file_issue(self.config, self.state, self.payload())
        self.assertEqual(result["issues"][0]["addendum_to"], 1)
        self.assertEqual(len(self.gh.issues["org/app"]), 1)
        self.assertTrue(any(c[:2] == ["issue", "comment"] for c in self.gh.calls))

    def test_context_relay_waits_for_the_quiet_period(self):
        filing.file_issue(self.config, self.state, self.payload())
        url = self.payload()["thread_url"]
        self.config["context_quiet_seconds"] = 0
        filing.queue_context(self.config, self.state, {"thread_url": url, "new_messages": [{"author": "bob", "content": "ping @alice", "timestamp": "t"}]})
        filing.flush_context(self.config, self.state)
        comment = next(c for c in self.gh.calls if c[:2] == ["issue", "comment"])
        body = comment[comment.index("--body") + 1]
        self.assertTrue(body.startswith(self.config["marker"]))
        self.assertIn("`@alice`", body)
        self.assertEqual(self.state.read()["pending_context"], {})

    def test_nudge_only_when_stale_and_only_once(self):
        filing.file_issue(self.config, self.state, self.payload())
        url = self.payload()["thread_url"]
        fresh = filing.queue_nudge(self.config, self.state, {"thread_url": url, "last_activity_at": iso(-60)})
        self.assertFalse(fresh["queued"])
        old = iso(-8 * 24 * 3600)
        self.assertTrue(filing.queue_nudge(self.config, self.state, {"thread_url": url, "last_activity_at": old})["queued"])
        self.assertFalse(filing.queue_nudge(self.config, self.state, {"thread_url": url, "last_activity_at": old})["queued"])

    def test_ack_removes_updates(self):
        filing.enqueue(self.state, "close_out", {"message": "x"})
        update_id = self.state.read()["updates"][0]["update_id"]
        self.assertEqual(filing.ack(self.state, [update_id]), 1)
        self.assertEqual(self.state.read()["updates"], [])


class ScanTests(Base):
    def test_first_announce_scan_baselines_without_posting(self):
        for i in range(5):
            self.gh.add_issue("org/app", f"Old issue {i}", labels=["bug"])
        scans.announce_native_issues(self.config, self.state)
        self.assertEqual(self.state.read()["updates"], [])
        self.gh.add_issue("org/app", "Brand new", labels=["enhancement"], author="dev")
        scans.announce_native_issues(self.config, self.state)
        updates = self.state.read()["updates"]
        self.assertEqual([u["title"] for u in updates], ["Brand new"])
        self.assertEqual(updates[0]["category"], "enhancement")
        self.assertEqual(updates[0]["author"], "dev")
        scans.announce_native_issues(self.config, self.state)
        self.assertEqual(len(self.state.read()["updates"]), 1)

    def test_unlabeled_issue_waits_then_gets_a_guessed_category(self):
        scans.announce_native_issues(self.config, self.state)
        self.gh.add_issue("org/app", "App crashes on start", created=iso(-30))
        scans.announce_native_issues(self.config, self.state)
        self.assertEqual(self.state.read()["updates"], [])
        self.gh.issues["org/app"][0]["createdAt"] = iso(-7200)
        scans.announce_native_issues(self.config, self.state)
        self.assertEqual(self.state.read()["updates"][0]["category"], "bug")

    def test_discord_filed_issues_are_not_announced_again(self):
        scans.announce_native_issues(self.config, self.state)
        filing.file_issue(self.config, self.state, self.payload())
        scans.announce_native_issues(self.config, self.state)
        self.assertEqual(self.state.read()["updates"], [])

    def test_close_out_is_queued_once_per_issue(self):
        filing.file_issue(self.config, self.state, self.payload())
        scans.check_closed_issues(self.config, self.state)
        self.assertEqual(self.state.read()["updates"], [])
        self.gh.issues["org/app"][0]["state"] = "CLOSED"
        self.gh.issues["org/app"][0]["stateReason"] = "COMPLETED"
        scans.check_closed_issues(self.config, self.state)
        scans.check_closed_issues(self.config, self.state)
        updates = self.state.read()["updates"]
        self.assertEqual(len(updates), 1)
        self.assertEqual(updates[0]["type"], "close_out")

    def test_comment_scan_baseline_marker_bots_and_dedupe(self):
        repo = "org/app"
        filing.file_issue(self.config, self.state, self.payload())
        url = self.gh.issues[repo][0]["url"]
        scans.scan_repo_comments(self.config, self.state, repo)  # sets the cursor, mirrors nothing
        self.state.read()
        with self.state.edit() as data:
            data["comment_cursors"][repo] = iso(-3600)
        def comment(cid, body, login="dev", kind="User"):
            return {"id": cid, "body": body, "user": {"login": login, "type": kind}, "html_url": f"{url}#issuecomment-{cid}",
                    "created_at": iso(-100 + cid), "updated_at": iso(-100 + cid)}
        self.gh.comments[f"repos/{repo}/issues/comments"] = [
            comment(1, "A real comment"),
            comment(2, f"{self.config['marker']}\n- relayed"),
            comment(3, "bot noise", login="ci[bot]", kind="Bot"),
            comment(4, "   "),
        ]
        scans.scan_repo_comments(self.config, self.state, repo)
        scans.scan_repo_comments(self.config, self.state, repo)
        updates = [u for u in self.state.read()["updates"] if u["type"] == "github_comment"]
        self.assertEqual([u["body"] for u in updates], ["A real comment"])

    def test_pr_scan_baseline_then_new_pr_and_routine_skip(self):
        repo = "org/app"
        def pr(n, login, state="OPEN"):
            return {"number": n, "title": f"PR {n}", "body": "", "url": f"https://github.com/{repo}/pull/{n}",
                    "author": {"login": login}, "state": state, "isDraft": False, "baseRefName": "main", "headRefName": f"b{n}",
                    "closingIssuesReferences": [], "createdAt": iso(-10)}
        self.gh.prs[repo] = [pr(1, "someone")]
        scans.scan_pull_requests(self.config, self.state)
        self.assertEqual(self.state.read()["updates"], [])
        self.gh.prs[repo] = [pr(1, "someone"), pr(2, "newbie"), pr(3, "owner"), pr(4, "dependabot[bot]")]
        scans.scan_pull_requests(self.config, self.state)
        opened = [u for u in self.state.read()["updates"] if u["type"] == "github_pr_open"]
        self.assertEqual([u["number"] for u in opened], [2])

    def test_pr_state_change_is_announced_after_the_thread_exists(self):
        repo = "org/app"
        base = {"number": 5, "title": "PR 5", "body": "", "url": f"https://github.com/{repo}/pull/5", "author": {"login": "newbie"},
                "state": "OPEN", "isDraft": False, "baseRefName": "main", "headRefName": "b", "closingIssuesReferences": [], "createdAt": iso(-10)}
        self.gh.prs[repo] = []
        scans.scan_pull_requests(self.config, self.state)
        self.gh.prs[repo] = [base]
        scans.scan_pull_requests(self.config, self.state)
        self.gh.prs[repo] = [{**base, "state": "MERGED", "mergedBy": {"login": "owner"}}]
        scans.scan_pull_requests(self.config, self.state)
        kinds = [u["type"] for u in self.state.read()["updates"]]
        self.assertEqual(kinds, ["github_pr_open", "github_pr_state"])

    def test_comment_on_a_pr_without_a_thread_holds_the_cursor(self):
        repo = "org/app"
        pr_url = f"https://github.com/{repo}/pull/9"
        with self.state.edit() as data:
            data["pr_mirrors"][pr_url] = {"repo": repo, "state": "OPEN", "announced": True}
            data["comment_cursors"][repo] = iso(-3600)
        self.gh.comments[f"repos/{repo}/issues/comments"] = [
            {"id": 7, "body": "early comment", "user": {"login": "dev", "type": "User"}, "html_url": f"{pr_url}#issuecomment-7",
             "created_at": iso(-60), "updated_at": iso(-60)}]
        scans.scan_repo_comments(self.config, self.state, repo)
        self.assertEqual(self.state.read()["updates"], [])
        self.assertLess(self.state.read()["comment_cursors"][repo], iso(-60))
        scans.link_pr(self.config, self.state, {"thread_url": "https://discord.com/channels/1/2/9", "pr_url": pr_url})
        scans.scan_repo_comments(self.config, self.state, repo)
        self.assertEqual(len(self.state.read()["updates"]), 1)


if __name__ == "__main__":
    unittest.main()
