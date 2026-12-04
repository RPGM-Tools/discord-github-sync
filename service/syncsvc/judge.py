"""Duplicate detection. Code builds the shortlist and owns every threshold; a model, if you add one, only answers questions."""

from . import hooks
from .text import tokens


def shortlist(title, body, issues, limit):
    """The `limit` issues sharing the most words with the new report, best first."""
    wanted = set(tokens(f"{title} {body}"))
    if not wanted:
        return []
    scored = []
    for issue in issues:
        have = set(tokens(f"{issue.get('title', '')} {issue.get('body', '')}"))
        shared = wanted & have
        if not shared:
            continue
        score = len(shared) / max(1, len(wanted | have)) + 0.5 * len(set(tokens(issue.get("title", ""))) & wanted) / max(1, len(set(tokens(issue.get("title", "")))))
        scored.append((score, issue))
    scored.sort(key=lambda pair: -pair[0])
    return [dict(issue, _score=round(score, 3)) for score, issue in scored[:limit]]


def lexical_verdict(candidates, settings):
    """The no-model judge: flag a likely duplicate for a person, never merge."""
    if candidates and candidates[0]["_score"] >= settings["lexical_flag_score"]:
        top = candidates[0]
        return {"duplicate_of": top["number"], "addendum": False, "reason": f"shares many words with #{top['number']}"}
    return {}


def model_verdict(config, title, body, candidates, settings):
    """Ask the `duplicate` hook. It must answer {pick, probability, overlap, relation}; this code applies the thresholds."""
    lines = [
        {"number": c["number"], "title": c.get("title", ""), "excerpt": (c.get("body") or "")[:350], "state": c.get("state", "")}
        for c in candidates
    ]
    answer = hooks.call(config, "duplicate", {"title": title, "body": body[:1500], "candidates": lines})
    if answer is None:
        return None
    pick = answer.get("pick")
    probability = float(answer.get("probability", 0))
    overlap = float(answer.get("overlap", 0))
    if pick is None or probability < settings["min_pick_probability"] or overlap < settings["min_overlap"]:
        return {}
    if answer.get("relation") == "separate":
        return {"complements": pick}
    if answer.get("relation") == "addendum" and probability >= settings["addendum_min_probability"]:
        return {"duplicate_of": pick, "addendum": True, "reason": answer.get("reason", "adds detail to an existing issue")}
    return {"duplicate_of": pick, "addendum": False, "reason": answer.get("reason", "looks like the same problem")}


def assess(config, title, body, issues):
    settings = config["judge"]
    candidates = shortlist(title, body, issues, settings["shortlist"])
    if not candidates:
        return {}
    try:
        verdict = model_verdict(config, title, body, candidates, settings)
    except (hooks.HookError, ValueError, TypeError):
        verdict = None  # a broken judge falls back to the plain rule rather than blocking filing
    if verdict is None:
        verdict = lexical_verdict(candidates, settings)
    return verdict
