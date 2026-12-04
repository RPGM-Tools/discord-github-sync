#!/usr/bin/env python3
"""Sample closeout hook: the sentence posted on a thread when its issue closes.

Reads {"issue": {title, url, stateReason, ...}} on stdin and prints {"message": "..."}.
Remove the hook from the config to get the built-in wording instead.
"""

import json
import sys

WORDING = {
    "COMPLETED": "This report was resolved on GitHub",
    "NOT_PLANNED": "This report was closed as not planned on GitHub",
}


def main():
    issue = json.load(sys.stdin)["issue"]
    lead = WORDING.get(issue.get("stateReason") or "", "This report was closed on GitHub")
    print(json.dumps({"message": f"{lead}: {issue.get('title', '')}\n{issue['url']}"}))


if __name__ == "__main__":
    main()
