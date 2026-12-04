"""The background scans that watch GitHub and queue updates for the bot."""

import logging
import re
import time
import uuid

from . import config as cfg
from . import gh, hooks
from .text import (
    BUG_WORDS, ISSUE_URL_RE, age_seconds, clean_body, is_bot_user, minus_second, split_issue_url, utc_iso,
)

LOG = logging.getLogger("syncsvc.scans")
PR_URL_RE = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)/?")
ISSUE_REF_RE = re.compile(
    r"(?:https://github\.com/([\w.-]+/[\w.-]+)/issues/(\d+))|(?:(?<![\w/])([\w.-]+/[\w.-]+)#(\d+))|(?:(?<![\w/&])#(\d+))"
)
PR_FIELDS = "number,title,body,url,author,state,isDraft,mergedAt,mergedBy,createdAt,baseRefName,headRefName,closingIssuesReferences"


# --- GitHub-native issues -> Discord threads -------------------------------------------------

def issue_category(config, issue, labels):
    """bug or enhancement from the labels; None while an unlabeled issue waits out its grace period."""
    if "bug" in labels:
        return "bug"
    if "enhancement" in labels:
        return "enhancement"
    if issue.get("createdAt") and age_seconds(issue["createdAt"]) < config["unlabeled_grace_seconds"]:
        return None
    return "bug" if BUG_WORDS.search(issue.get("title") or "") else "enhancement"


def announce_native_issues(config, state):
    """Open a Discord thread for every open issue that did not come from Discord.

    The first scan of a tracker records its open issues as announced and posts none."""
    found_by_tracker = {}
    for tracker in cfg.trackers(config):
        found_by_tracker[tracker] = gh.run_json(
            "issue", "list", "--repo", tracker, "--state", "open", "--limit", "500",
            "--json", "number,url,title,body,labels,author,createdAt", default=[],
        )
    with state.edit() as data:
        for tracker, found in list(found_by_tracker.items()):
            if tracker not in data["announce_baselines"]:
                now = utc_iso()
                for issue in found:
                    data["github_announced"].setdefault(issue["url"], {"announced_at": now, "baseline": True})
                data["announce_baselines"][tracker] = now
                LOG.info("baselined %d open issue(s) on %s without announcing", len(found), tracker)
                del found_by_tracker[tracker]
        linked = {r["issue_url"] for records in data["issues"].values() for r in records}
        announced = set(data["github_announced"])
    for tracker, found in found_by_tracker.items():
        for issue in found:
            if issue["url"] in linked or issue["url"] in announced:
                continue
            labels = {label.get("name") for label in issue.get("labels", []) if isinstance(label, dict)}
            category = issue_category(config, issue, labels)
            if category is None:
                continue
            project = cfg.project_for_issue_url(config, issue["url"], labels)
            login = (issue.get("author") or {}).get("login") or "unknown"
            update = {
                "update_id": str(uuid.uuid4()), "type": "github_issue_announce", "issue_url": issue["url"],
                "title": issue["title"], "body": clean_body(issue.get("body"), config["mirror_body_limit"]),
                "author": login, "category": category, "project": project, "labels": sorted(labels),
            }
            announce = hooks.call(config, "announce", dict(update))
            if announce:
                # The text may be rewritten by a hook; the author and links never are.
                update["title"] = str(announce.get("title") or update["title"])
                update["body"] = str(announce.get("body") or update["body"])
            with state.edit() as data:
                if issue["url"] in data["github_announced"]:
                    continue
                data["github_announced"][issue["url"]] = {"announced_at": utc_iso(), "update_id": update["update_id"]}
                data["updates"].append(update)


# --- close-outs ------------------------------------------------------------------------------

def closeout_message(config, snapshot):
    result = hooks.call(config, "closeout", {"issue": snapshot})
    if result and result.get("message"):
        return str(result["message"])
    reason = {"COMPLETED": "completed", "NOT_PLANNED": "closed as not planned"}.get(snapshot.get("stateReason") or "", "closed")
    return f"This report was {reason} on GitHub: {snapshot.get('title', '')}. {snapshot['url']}"


def check_closed_issues(config, state):
    """Queue one close-out per linked issue when it closes. Network calls happen outside the lock."""
    data = state.read()
    due = [(thread, dict(rec)) for thread, records in data["issues"].items() for rec in records if not rec.get("closed_seen")]
    for thread, record in due:
        repo, _kind, number = split_issue_url(record["issue_url"])
        snapshot = gh.run_json(
            "issue", "view", str(number), "--repo", repo, "--json", "number,url,state,stateReason,title,body,labels", default={},
        )
        if snapshot.get("state") != "CLOSED":
            continue
        message = closeout_message(config, snapshot)
        with state.edit() as live:
            current = next((r for r in live["issues"].get(thread, []) if r["issue_url"] == record["issue_url"]), None)
            if current is None or current.get("closed_seen"):
                continue
            current["closed_seen"] = True
            live["updates"].append({
                "update_id": str(uuid.uuid4()), "type": "close_out", "thread_url": thread, "issue_url": record["issue_url"],
                "message": message, "state_reason": snapshot.get("stateReason"), "project": record.get("project"),
            })


# --- pull requests ---------------------------------------------------------------------------

def is_routine_pr(config, pr):
    """Bot and owner PRs only get a thread when a linked issue already has one."""
    author = (pr or {}).get("author")
    if not isinstance(author, dict):
        return False
    login = str(author.get("login") or "").lower()
    owner = config.get("owner_login", "").lower()
    return author.get("is_bot") is True or login.startswith("app/") or login.endswith("[bot]") or (owner and login == owner)


def refs_in_pr(pr, default_tracker):
    refs = [r["url"] for r in pr.get("closingIssuesReferences") or [] if isinstance(r, dict) and r.get("url")]
    for match in ISSUE_REF_RE.finditer(f"{pr.get('title', '')}\n{pr.get('body') or ''}"):
        repo = match.group(1) or match.group(3) or default_tracker
        number = match.group(2) or match.group(4) or match.group(5)
        refs.append(f"https://github.com/{repo}/issues/{number}")
    return list(dict.fromkeys(refs))[:20]


def threads_for(state, refs):
    wanted = set(refs)
    return [
        {"issue_url": r["issue_url"], "thread_url": thread}
        for thread, records in state.read()["issues"].items() for r in records if r["issue_url"] in wanted
    ]


def pr_category(threads):
    for thread in threads:
        repo, _kind, number = split_issue_url(thread["issue_url"])
        try:
            labels = gh.run_json("issue", "view", str(number), "--repo", repo, "--json", "labels", default={}).get("labels", [])
        except Exception:
            LOG.exception("could not read labels of %s", thread["issue_url"])
            continue
        if any(isinstance(label, dict) and label.get("name") == "bug" for label in labels):
            return "bug"
    return "enhancement"


def scan_pull_requests(config, state):
    for repo in cfg.mirror_repos(config):
        key, _project = cfg.project_for_repo(config, repo)
        try:
            prs = gh.run_json("pr", "list", "--repo", repo, "--state", "all", "--limit", str(config["pr_list_limit"]), "--json", PR_FIELDS, default=[])
        except Exception:
            LOG.exception("pull request scan failed for %s", repo)
            continue
        data = state.read()
        first_scan = repo not in data["pr_baselines"]
        known = dict(data["pr_mirrors"])
        prepared = {}
        if not first_scan:
            for pr in prs:
                record = known.get(pr["url"])
                base = {"pr_url": pr["url"], "repo": repo, "number": pr["number"], "title": pr.get("title", ""), "project": key}
                base["issue_threads"] = threads_for(state, refs_in_pr(pr, repo))
                if record is None:
                    prepared[pr["url"]] = {
                        **base, "type": "github_pr_open", "body": clean_body(pr.get("body"), config["mirror_body_limit"]),
                        "author": (pr.get("author") or {}).get("login") or "unknown", "state": pr["state"],
                        "draft": bool(pr.get("isDraft")), "base": pr.get("baseRefName"), "head": pr.get("headRefName"),
                        "category": pr_category(base["issue_threads"]),
                    }
                elif record.get("announced") and record.get("state") != pr["state"]:
                    outcome = {"MERGED": "merged", "CLOSED": "closed"}.get(pr["state"], "reopened")
                    prepared[pr["url"]] = {**base, "type": "github_pr_state", "state": outcome, "actor": (pr.get("mergedBy") or {}).get("login")}
        with state.edit() as live:
            mirrors = live["pr_mirrors"]
            for pr in prs:
                url = pr["url"]
                if first_scan:
                    mirrors.setdefault(url, {"repo": repo, "state": pr["state"], "announced": False})
                elif url in prepared:
                    update = prepared[url]
                    record = mirrors.get(url)
                    if record is None:
                        if is_routine_pr(config, pr) and not update["issue_threads"]:
                            mirrors[url] = {"repo": repo, "state": pr["state"], "announced": False}
                            continue
                        mirrors[url] = {"repo": repo, "state": "OPEN", "announced": True, "project": key, "number": pr["number"]}
                    elif update["type"] == "github_pr_state":
                        record["state"] = pr["state"]
                        update["thread_url"] = record.get("thread_url")
                    else:
                        continue
                    live["updates"].append({"update_id": str(uuid.uuid4()), **update})
                elif url in mirrors and not mirrors[url].get("announced"):
                    mirrors[url]["state"] = pr["state"]
            if first_scan:
                live["pr_baselines"][repo] = utc_iso()
                LOG.info("baselined %d existing pull request(s) on %s", len(prs), repo)


def link_pr(config, state, payload):
    if not isinstance(payload, dict) or not {"thread_url", "pr_url"} <= payload.keys():
        raise ValueError("pr link body requires thread_url and pr_url")
    match = PR_URL_RE.fullmatch(payload["pr_url"])
    if not match or match.group(1) not in cfg.mirror_repos(config):
        raise ValueError("pr_url is outside the mirrored repositories")
    with state.edit() as data:
        record = data["pr_mirrors"].setdefault(payload["pr_url"], {"repo": match.group(1), "state": "OPEN", "announced": True})
        record["announced"] = True
        record["thread_url"] = payload["thread_url"]
    return {"linked": True}


# --- comments, review comments and reviews ---------------------------------------------------

def recent_reviews(state, repo, since):
    mirrors = state.read()["pr_mirrors"]
    open_prs = [url for url, r in mirrors.items() if r.get("announced") and r.get("repo") == repo and r.get("state") == "OPEN"]
    found = []
    for url in open_prs:
        number = PR_URL_RE.fullmatch(url).group(2)
        try:
            reviews = gh.run_json("api", f"repos/{repo}/pulls/{number}/reviews?per_page=100", default=[])
        except Exception:
            LOG.exception("review scan failed for %s", url)
            continue
        found.extend({**r, "html_url": r.get("html_url") or f"{url}#pullrequestreview-{r.get('id')}"} for r in reviews if (r.get("submitted_at") or "") > since)
    return found


def destinations(data, html_url):
    """(kind, canonical URL, thread URLs) for a comment URL, or None when nothing mirrors it."""
    match = ISSUE_URL_RE.match(html_url or "")
    if not match:
        return None
    repo, what, number = match.groups()
    canonical = f"https://github.com/{repo}/{what}/{number}"
    if what == "pull":
        record = data["pr_mirrors"].get(canonical)
        if not record or not record.get("announced"):
            return None
        return "pull request", canonical, [record["thread_url"]] if record.get("thread_url") else []
    urls = [thread for thread, records in data["issues"].items() if any(r["issue_url"] == canonical for r in records)]
    return ("issue", canonical, urls) if urls else None


def comment_update(config, kind, item, subject, canonical, thread_url):
    update = {
        "update_id": str(uuid.uuid4()), "type": "github_comment", "kind": kind, "subject": subject, "subject_url": canonical,
        "thread_url": thread_url, "comment_id": f"{kind}:{item['id']}", "author": (item.get("user") or {}).get("login") or "unknown",
        "html_url": item.get("html_url"), "body": clean_body(item.get("body"), config["mirror_body_limit"]),
        "created_at": item.get("created_at") or item.get("submitted_at"),
    }
    if kind == "review_comment":
        update["path"] = item.get("path")
    if kind == "review":
        update["review_state"] = item.get("state")
    return update


def scan_repo_comments(config, state, repo):
    cursor = state.read()["comment_cursors"].get(repo)
    if cursor is None:
        with state.edit() as data:
            data["comment_cursors"][repo] = utc_iso()
        return
    items = [("comment", i) for i in gh.api_since(f"repos/{repo}/issues/comments", cursor)]
    items += [("review_comment", i) for i in gh.api_since(f"repos/{repo}/pulls/comments", cursor)]
    items += [("review", i) for i in recent_reviews(state, repo, cursor)]
    if not items:
        return
    items.sort(key=lambda pair: pair[1].get("created_at") or pair[1].get("submitted_at") or "")
    marker = config["marker"]
    with state.edit() as data:
        seen = data["mirrored_comments"]
        newest, hold = cursor, None
        for kind, item in items:
            updated = item.get("updated_at") or item.get("submitted_at") or item.get("created_at") or ""
            key = f"{kind}:{item.get('id')}"
            body = (item.get("body") or "").strip()
            stock = kind == "review" and item.get("state") in {"APPROVED", "CHANGES_REQUESTED"}
            skip = key in seen or is_bot_user(item.get("user")) or body.startswith(marker) or (not body and not stock)
            where = None if skip else destinations(data, item.get("html_url", ""))
            if where and where[0] == "pull request" and not where[2]:
                created = item.get("created_at") or item.get("submitted_at") or ""
                if not created or age_seconds(created) < config["mirror_defer_seconds"]:
                    hold = hold or updated  # the PR thread is not linked yet; look at this comment again next scan
                    continue
            if where:
                subject, canonical, threads = where
                if kind == "review" and not body:
                    item = {**item, "body": "Approved this pull request." if item.get("state") == "APPROVED" else "Requested changes."}
                for thread in threads:
                    data["updates"].append(comment_update(config, kind, item, subject, canonical, thread))
            if not skip:
                seen[key] = utc_iso()
            if updated > newest and (hold is None or updated < hold):
                newest = updated
        if hold is not None:
            newest = min(newest, max(minus_second(hold), cursor))
        limit = config["mirror_seen_limit"]
        if len(seen) > limit:
            for key in sorted(seen, key=seen.get)[: len(seen) - limit // 2]:
                del seen[key]
        data["comment_cursors"][repo] = newest


def scan_comments(config, state):
    for repo in cfg.mirror_repos(config):
        try:
            scan_repo_comments(config, state, repo)
        except Exception:
            LOG.exception("comment scan failed for %s", repo)


# --- loops -----------------------------------------------------------------------------------

def reconcile_loop(config, state):
    while True:
        for step in (announce_native_issues, check_closed_issues):
            try:
                step(config, state)
            except Exception:
                LOG.exception("%s failed", step.__name__)
        time.sleep(config["reconcile_scan_seconds"])


def mirror_loop(config, state):
    while True:
        for step in (scan_pull_requests, scan_comments):
            try:
                step(config, state)
            except Exception:
                LOG.exception("%s failed", step.__name__)
        time.sleep(config["mirror_scan_seconds"])
