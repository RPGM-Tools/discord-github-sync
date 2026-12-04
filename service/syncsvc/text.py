"""Small pure helpers for text and time."""

import re
from datetime import datetime, timedelta, timezone

STOPWORDS = frozenset(
    "a an and are as at be but by for from has have i if in is it its my not of on or so that the their there "
    "this to was were when which with would you your can could does did do not no yes just also than then into".split()
)

ISSUE_URL_RE = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/(issues|pull)/(\d+)")
BUG_WORDS = re.compile(
    r"(?i)(bug|crash(?:es|ed)?|broken|breaks?|fails?|failed|failing|error|exception|regression|incorrect|wrong|"
    r"stuck|hangs?|freezes?|not working|does not work|doesn't work)"
)


def utc_iso(moment=None):
    return (moment or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def age_seconds(value):
    return (datetime.now(timezone.utc) - parse_iso(value)).total_seconds()


def minus_second(value):
    return utc_iso(parse_iso(value) - timedelta(seconds=1))


def tokens(text):
    return [word for word in re.findall(r"[a-z0-9]{3,}", (text or "").lower()) if word not in STOPWORDS]


def neutralize_mentions(text):
    """Wrap @names in code so relayed text never pings an account."""
    return re.sub(r"(?<![\w`@])@([A-Za-z0-9][A-Za-z0-9-]*)", r"`@\1`", text or "")


def clean_body(text, limit):
    """Strip comment blocks and collapsible sections, normalize line ends, and cap the length."""
    body = re.sub(r"<!--.*?-->|<details>.*?</details>", "", text or "", flags=re.DOTALL | re.IGNORECASE)
    body = body.replace("\r\n", "\n").strip()
    if len(body) > limit:
        body = body[:limit].rstrip() + "\n(Shortened. The full text is on GitHub.)"
    return body


def followup_body(marker, messages):
    lines = [marker, ""]
    lines.extend(f"- {m['author']} ({m.get('timestamp', '')}): {neutralize_mentions(m['content'])}" for m in messages)
    return "\n".join(lines)


def split_issue_url(issue_url):
    match = ISSUE_URL_RE.fullmatch(issue_url)
    if not match:
        raise ValueError(f"not a GitHub issue or pull request URL: {issue_url}")
    return match.group(1), match.group(2), int(match.group(3))


def is_bot_user(user):
    return not isinstance(user, dict) or user.get("type") == "Bot" or str(user.get("login", "")).endswith("[bot]")
