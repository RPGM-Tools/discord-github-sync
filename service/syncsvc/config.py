"""Configuration: one JSON file, with environment overrides for the numbers you tune."""

import json
import os

DEFAULTS = {
    "host": "127.0.0.1",
    "port": 8787,
    "state_path": "state.json",
    "source_platform": "discord",
    "owner_login": "",
    "marker": "Community thread follow-up:",
    "context_quiet_seconds": 300,
    "needs_info_seconds": 7 * 24 * 3600,
    "unlabeled_grace_seconds": 3600,
    "mirror_scan_seconds": 180,
    "reconcile_scan_seconds": 900,
    "mirror_body_limit": 6000,
    "mirror_seen_limit": 6000,
    "mirror_defer_seconds": 24 * 3600,
    "pr_list_limit": 40,
    "projects": {},
    "hooks": {},
    "judge": {
        "shortlist": 8,
        "min_pick_probability": 0.70,
        "min_overlap": 2.5,
        "addendum_min_probability": 0.85,
        "lexical_flag_score": 0.55,
    },
}

ENV_NUMBERS = {
    "SYNC_PORT": ("port", int),
    "SYNC_CONTEXT_QUIET_SECONDS": ("context_quiet_seconds", int),
    "SYNC_NEEDS_INFO_SECONDS": ("needs_info_seconds", int),
    "SYNC_MIRROR_SCAN_SECONDS": ("mirror_scan_seconds", int),
    "SYNC_RECONCILE_SCAN_SECONDS": ("reconcile_scan_seconds", int),
}


def load(path):
    with open(path, encoding="utf-8") as handle:
        raw = json.load(handle)
    config = json.loads(json.dumps(DEFAULTS))
    for key, value in raw.items():
        if isinstance(value, dict) and isinstance(config.get(key), dict) and key not in ("projects", "hooks"):
            config[key].update(value)
        else:
            config[key] = value
    for name, (key, cast) in ENV_NUMBERS.items():
        if os.environ.get(name):
            config[key] = cast(os.environ[name])
    validate(config)
    return config


def validate(config):
    if not config["projects"]:
        raise ValueError("config needs at least one entry under 'projects'")
    for key, project in config["projects"].items():
        for field in ("name", "tracker"):
            if not isinstance(project.get(field), str) or not project[field]:
                raise ValueError(f"project '{key}' needs a '{field}' string")
        if "/" not in project["tracker"]:
            raise ValueError(f"project '{key}' tracker must look like owner/name")
    if config["host"] not in ("127.0.0.1", "::1", "localhost"):
        raise ValueError("host must be a loopback address; put a proxy in front if you need more")


def trackers(config):
    return sorted({project["tracker"] for project in config["projects"].values()})


def mirror_repos(config):
    """Every repository whose pull requests and comments are mirrored."""
    repos = set(trackers(config))
    for project in config["projects"].values():
        repos.update(project.get("extra_pr_repos", []))
    return sorted(repos)


def project_for_repo(config, repo):
    for key, project in config["projects"].items():
        if repo == project["tracker"] or repo in project.get("extra_pr_repos", []):
            return key, project
    return None, None


def project_for_issue_url(config, issue_url, labels=()):
    """The project key for a tracker issue. With a shared tracker, a `project:<key>` label decides."""
    repo = "/".join(issue_url.split("/")[3:5])
    candidates = [(key, project) for key, project in config["projects"].items() if project["tracker"] == repo]
    if len(candidates) == 1:
        return candidates[0][0]
    wanted = {f"project:{key}": key for key, _ in candidates}
    for label in labels:
        if label in wanted:
            return wanted[label]
    return candidates[0][0] if candidates else None
