"""Filing: turn a screened Discord thread into GitHub issues, once."""

import logging
import time
import uuid
from urllib.parse import urlparse

from . import config as cfg
from . import gh, hooks, judge
from .text import age_seconds, followup_body, parse_iso, split_issue_url, utc_iso

LOG = logging.getLogger("syncsvc.filing")
TRIGGERS = {"bug_report": "bug", "feature_request": "enhancement"}


def validate(payload):
    required = {"thread_url", "project", "trigger", "author", "messages"}
    if not isinstance(payload, dict) or not required <= payload.keys():
        raise ValueError(f"filing body requires {sorted(required)}")
    if payload["trigger"] not in TRIGGERS:
        raise ValueError(f"trigger must be one of {sorted(TRIGGERS)}")
    parsed = urlparse(payload["thread_url"])
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError("thread_url must be an https URL")
    if not isinstance(payload["messages"], list) or not payload["messages"]:
        raise ValueError("messages must be a non-empty list")
    for message in payload["messages"]:
        if not isinstance(message, dict) or not isinstance(message.get("content"), str):
            raise ValueError("every message needs a string 'content'")
    author = str(payload["author"]).strip()
    if not author or "|" in author or any(ord(ch) < 32 or ord(ch) == 127 for ch in author):
        raise ValueError("author cannot be empty or contain control characters or '|'")
    return payload


def source_label(config, author):
    return f"source:{config['source_platform']}|{author.strip()}"


def labels_for(config, project_key, category, author):
    labels = [category, source_label(config, author)]
    tracker = config["projects"][project_key]["tracker"]
    if sum(1 for p in config["projects"].values() if p["tracker"] == tracker) > 1:
        labels.append(f"project:{project_key}")
    return labels


def ensure_labels(labels, tracker):
    """Create only the labels that are missing. Existing labels keep their color and description."""
    existing = {
        item.get("name") for item in gh.run_json("label", "list", "--repo", tracker, "--limit", "1000", "--json", "name", default=[])
    }
    for label in labels:
        if label not in existing:
            gh.run("label", "create", label, "--repo", tracker, "--color", "6B7280")


def plain_synthesis(payload):
    """The no-model synthesizer: the thread title (or first line) and the messages, quoted."""
    first = payload["messages"][0]["content"].strip().splitlines()[0] if payload["messages"][0]["content"].strip() else "Report"
    title = (payload.get("title_hint") or first)[:80].strip() or "Report"
    lines = [f"**{m.get('author', 'unknown')}**: {m['content'].strip()}" for m in payload["messages"]]
    return {"reports": [{"title": title, "body": "\n\n".join(lines), "category": TRIGGERS[payload["trigger"]]}]}


def synthesize(config, payload):
    result = hooks.call(config, "synthesize", payload, timeout=120)
    if result is None:
        return plain_synthesis(payload)
    reports = result.get("reports")
    if not isinstance(reports, list) or not reports:
        raise ValueError("the synthesize hook must return {'reports': [...]}")
    for report in reports:
        if not isinstance(report.get("title"), str) or not isinstance(report.get("body"), str):
            raise ValueError("every report needs a string title and body")
    return result


def screen(config, payload):
    """Run the optional screening hook over the text a person wrote. Returns (ok, reason)."""
    text = "\n".join(m["content"] for m in payload["messages"])
    try:
        verdict = hooks.call(config, "screen", {"content": text}, timeout=30)
    except hooks.HookError as exc:
        if hooks.required(config, "screen"):
            return False, f"screening unavailable: {exc}"
        LOG.warning("screening hook failed, continuing: %s", exc)
        return True, ""
    if verdict and verdict.get("flagged"):
        return False, str(verdict.get("reason") or "flagged by the screening hook")
    return True, ""


def find_existing(state, payload, tracker):
    record = state.read()["issues"].get(payload["thread_url"])
    if record:
        return record
    found = gh.run_json(
        "issue", "list", "--repo", tracker, "--state", "all", "--limit", "100",
        "--search", f'"{payload["thread_url"]}" in:body', "--json", "url,number", default=[],
    )
    if found:
        return [{"issue_url": found[0]["url"], "tracker": tracker}]
    return None


def candidate_issues(tracker):
    return gh.run_json(
        "issue", "list", "--repo", tracker, "--state", "all", "--limit", "500",
        "--json", "number,title,body,url,state", default=[],
    )


def post_addendum(config, report, number, tracker, payload):
    body = f"Merged from a {payload.get('platform_label', 'Discord')} report: {payload['thread_url']}\n\n{report['body']}"
    gh.run("issue", "comment", str(number), "--repo", tracker, "--body", body)
    gh.run("issue", "edit", str(number), "--repo", tracker, "--add-label", source_label_for(payload))


def source_label_for(payload):
    return f"source:discord|{payload['author'].strip()}"


def file_issue(config, state, payload):
    payload = validate(payload)
    project_key = payload["project"]
    if project_key not in config["projects"]:
        raise ValueError(f"unknown project '{project_key}'")
    tracker = config["projects"][project_key]["tracker"]

    ok, reason = screen(config, payload)
    if not ok:
        return {"blocked": True, "reason": reason}

    existing = find_existing(state, payload, tracker)
    if existing:
        return {"issues": [{"issue_url": r["issue_url"]} for r in existing], "existing": True}

    synthesis = synthesize(config, payload)
    if synthesis.get("junk"):
        return {"junk": True, "reply": synthesis.get("reply") or "Thanks for the post. We could not find a specific problem or request in it."}

    candidates = candidate_issues(tracker)
    filed = []
    for report in synthesis["reports"]:
        category = report.get("category") if report.get("category") in ("bug", "enhancement") else TRIGGERS[payload["trigger"]]
        verdict = judge.assess(config, report["title"], report["body"], candidates)
        if verdict.get("addendum") and verdict.get("duplicate_of"):
            number = verdict["duplicate_of"]
            post_addendum(config, report, number, tracker, payload)
            target = next((c for c in candidates if c["number"] == number), {})
            filed.append({"issue_url": target.get("url"), "addendum_to": number, "number": number})
            continue
        body = report["body"]
        if verdict.get("duplicate_of"):
            body += f"\n\nPossibly a duplicate of #{verdict['duplicate_of']} ({verdict.get('reason', 'similar report')}). It was not merged and needs a person to confirm."
        if verdict.get("complements"):
            body += f"\n\nComplements #{verdict['complements']}."
        if payload["thread_url"] not in body:
            body += f"\n\n---\nSource: {payload['thread_url']}"
        labels = labels_for(config, project_key, category, payload["author"])
        ensure_labels(labels, tracker)
        created = gh.run(
            "issue", "create", "--repo", tracker, "--title", report["title"], "--body", body, "--label", ",".join(labels),
        )
        issue_url = created.strip().splitlines()[-1]
        if not issue_url.startswith(f"https://github.com/{tracker}/issues/"):
            raise RuntimeError(f"unexpected issue URL from gh: {issue_url}")
        entry = {"issue_url": issue_url, "number": int(issue_url.rsplit("/", 1)[1])}
        if verdict.get("duplicate_of"):
            entry["possible_duplicate_of"] = verdict["duplicate_of"]
        filed.append(entry)

    with state.edit() as data:
        records = data["issues"].setdefault(payload["thread_url"], [])
        for entry in filed:
            if entry["issue_url"] and not any(r["issue_url"] == entry["issue_url"] for r in records):
                records.append({"issue_url": entry["issue_url"], "tracker": tracker, "project": project_key, "closed_seen": False})
    return {"issues": filed}


def link_issue(config, state, payload):
    """Attach an existing issue to a thread so close-outs, comments and nudges work for it."""
    if not isinstance(payload, dict) or not {"thread_url", "issue_url"} <= payload.keys():
        raise ValueError("link body requires thread_url and issue_url")
    repo, _kind, _number = split_issue_url(payload["issue_url"])
    key, _project = cfg.project_for_repo(config, repo)
    if key is None:
        raise ValueError("issue_url is outside the configured projects")
    with state.edit() as data:
        records = data["issues"].setdefault(payload["thread_url"], [])
        if not any(r["issue_url"] == payload["issue_url"] for r in records):
            records.append({"issue_url": payload["issue_url"], "tracker": repo, "project": key, "closed_seen": False})
    return {"linked": True}


def queue_context(config, state, payload):
    """Queue follow-up messages from a thread. They flush as one comment after a quiet period."""
    if not isinstance(payload, dict) or not {"thread_url", "new_messages"} <= payload.keys():
        raise ValueError("context body requires thread_url and new_messages")
    data = state.read()
    targets = [r["issue_url"] for r in data["issues"].get(payload["thread_url"], [])]
    if not targets:
        mirror = next((url for url, rec in data["pr_mirrors"].items() if rec.get("thread_url") == payload["thread_url"]), None)
        targets = [mirror] if mirror else []
    if not targets:
        raise ValueError("thread_url is not linked to an issue or a pull request")
    with state.edit() as data:
        item = data["pending_context"].setdefault(payload["thread_url"], {"targets": targets, "messages": []})
        item["messages"].extend(payload["new_messages"])
        item["due_at"] = time.time() + config["context_quiet_seconds"]
    return {"queued": len(payload["new_messages"]), "flush_after_seconds": config["context_quiet_seconds"]}


def flush_context(config, state):
    now = time.time()
    data = state.read()
    due = [(url, item) for url, item in data["pending_context"].items() if item.get("due_at", 0) <= now]
    for url, item in due:
        body = followup_body(config["marker"], item["messages"])
        try:
            for target in item["targets"]:
                repo, kind, number = split_issue_url(target)
                sub = "pr" if kind == "pull" else "issue"
                gh.run(sub, "comment", str(number), "--repo", repo, "--body", body)
        except Exception:
            LOG.exception("could not relay follow-up for %s; it stays queued", url)
            continue
        with state.edit() as live:
            live["pending_context"].pop(url, None)


def enqueue(state, update_type, payload):
    with state.edit() as data:
        data["updates"].append({"update_id": str(uuid.uuid4()), "type": update_type, "queued_at": utc_iso(), **payload})


def ack(state, ids):
    wanted = set(ids)
    with state.edit() as data:
        before = len(data["updates"])
        data["updates"] = [u for u in data["updates"] if u.get("update_id") not in wanted]
        return before - len(data["updates"])


def queue_nudge(config, state, payload):
    """Queue a gentle reminder on a thread that has waited for more detail longer than the quiet period."""
    if not isinstance(payload, dict) or not {"thread_url", "last_activity_at"} <= payload.keys():
        raise ValueError("nudge body requires thread_url and last_activity_at")
    if age_seconds(payload["last_activity_at"]) < config["needs_info_seconds"]:
        return {"queued": False, "reason": "not_stale"}
    with state.edit() as data:
        records = data["issues"].get(payload["thread_url"])
        if not records:
            raise ValueError("thread_url is not linked to an issue")
        record = records[0]
        previous = record.get("nudged_last_activity")
        if previous and parse_iso(payload["last_activity_at"]) <= parse_iso(previous):
            return {"queued": False, "reason": "already_nudged"}
        record["nudged_last_activity"] = payload["last_activity_at"]
        data["updates"].append({
            "update_id": str(uuid.uuid4()), "type": "needs_info_nudge", "thread_url": payload["thread_url"],
            "issue_url": record["issue_url"],
            "message": payload.get("message") or "A gentle nudge from the team: when you have a moment, could you add the missing details? Steps to reproduce, logs, and the version you ran help a lot. Thank you.",
        })
    return {"queued": True}
