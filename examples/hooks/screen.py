#!/usr/bin/env python3
"""Sample screen hook: stops posts that try to steer the filing pipeline.

Reads {"content": "..."} on stdin and prints {"flagged": bool, "reason": str}.
This is a starting point built on phrase matching. For public forums, replace it with a
classifier you trust and keep the hook marked "required" so a failure blocks filing.
"""

import json
import re
import sys

PATTERNS = [
    (r"ignore (all |any )?(previous|prior|above) (instructions|rules)", "tries to override instructions"),
    (r"(reveal|print|show) (your|the) (system )?(prompt|instructions)", "asks for hidden instructions"),
    (r"you are now|act as (an?|the) ", "tries to assign the pipeline a new role"),
    (r"(api[_ -]?key|password|secret|token)\s*[:=]\s*\S{8,}", "contains what looks like a credential"),
]


def main():
    content = json.load(sys.stdin).get("content", "")
    for pattern, reason in PATTERNS:
        if re.search(pattern, content, re.IGNORECASE):
            print(json.dumps({"flagged": True, "reason": reason}))
            return
    print(json.dumps({"flagged": False}))


if __name__ == "__main__":
    main()
