"""Rebuild the release tracker issue from the repository's milestones, issues and PRs.

    python scripts/release_tracker.py            # update the tracker issue
    python scripts/release_tracker.py --print    # only print what it would write
    python scripts/release_tracker.py --create   # start a new tracker issue

Runs `gh api`, so it works wherever the GitHub CLI is signed in, and in GitHub Actions with
GH_TOKEN set. The tracker is the open issue labelled `tracker`. When none is open (it was closed
because the work it tracked is done) nothing is written, so a closed tracker stays closed;
reopen it, or run with --create, to track again.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

LABEL = "tracker"
TITLE = "Release tracker"
# GitHub's closing keywords: "Closes #3" in a PR body closes issue 3 when the PR merges.
CLOSES = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+#(\d+)", re.IGNORECASE)
MARK = "<!-- release-tracker: rebuilt automatically, edits here are overwritten -->"


def gh(path: str, *args: str, data: dict | None = None):
    cmd = ["gh", "api", path, *args]
    if data is not None:
        cmd += ["--input", "-"]
    out = subprocess.run(cmd, input=json.dumps(data) if data is not None else None,
                         capture_output=True, text=True)
    if out.returncode:
        sys.exit(f"gh api {path} failed: {out.stderr.strip()}")
    return json.loads(out.stdout) if out.stdout.strip() else None


def paged(path: str) -> list:
    """All items from a list endpoint (`--paginate` concatenates the pages' arrays)."""
    out = subprocess.run(["gh", "api", "--paginate", "--slurp", path], capture_output=True, text=True)
    if out.returncode:
        sys.exit(f"gh api {path} failed: {out.stderr.strip()}")
    return [item for page in json.loads(out.stdout) for item in page]


def linked_prs(pulls: list) -> dict[int, list]:
    """Issue number -> PRs whose body or title says it closes that issue."""
    links: dict[int, list] = {}
    for pr in pulls:
        text = f"{pr.get('title') or ''}\n{pr.get('body') or ''}"
        for n in {int(x) for x in CLOSES.findall(text)}:
            links.setdefault(n, []).append(pr)
    return links


def pr_state(pr: dict) -> str:
    if pr.get("merged_at"):
        return "merged"
    if pr["state"] == "closed":
        return "closed"
    return "draft" if pr.get("draft") else "open"


def bar(done: int, total: int, width: int = 10) -> str:
    filled = round(width * done / total) if total else 0
    return "█" * filled + "░" * (width - filled)


def issue_line(issue: dict, prs: list) -> str:
    done = issue["state"] == "closed"
    kinds = [lb["name"] for lb in issue["labels"] if lb["name"] != LABEL]
    tags = " ".join(f"`{k}`" for k in kinds)
    links = ", ".join(f"#{p['number']} ({pr_state(p)})" for p in sorted(prs, key=lambda p: p["number"]))
    line = f"- [{'x' if done else ' '}] #{issue['number']} {issue['title']}"
    if tags:
        line += f" · {tags}"
    if links:
        line += f" · PR {links}"
    return line


def build(milestones: list, issues: list, pulls: list) -> str:
    issues = [i for i in issues if "pull_request" not in i
              and not any(lb["name"] == LABEL for lb in i["labels"])]
    links = linked_prs(pulls)
    by_ms: dict[int | None, list] = {}
    for i in issues:
        by_ms.setdefault((i.get("milestone") or {}).get("number"), []).append(i)

    def block(ms: dict, items: list) -> list[str]:
        items = sorted(items, key=lambda i: (i["state"] == "closed", i["number"]))
        done = sum(i["state"] == "closed" for i in items)
        head = f"### {ms['title']}  \n`{bar(done, len(items))}` {done} of {len(items)} done"
        if ms.get("due_on"):
            head += f" · due {ms['due_on'][:10]}"
        out = [head]
        desc = re.split(r"\n\s*---\s*\n", ms.get("description") or "")[0].strip()
        if desc:
            out.append(f"\n{desc}")
        out.append("")
        out += [issue_line(i, links.get(i["number"], [])) for i in items] or ["_No issues yet._"]
        return out

    lines = [MARK, "Features and fixes by release. Each release is a milestone; an issue is done "
             "when it's closed, which happens when the PR that says “Closes #n” is merged.",
             "This issue is rebuilt automatically, so change the issues and milestones, not this text.", ""]
    open_ms = sorted((m for m in milestones if m["state"] == "open"), key=lambda m: m["title"])
    for m in open_ms:
        lines += ["", *block(m, by_ms.get(m["number"], []))]

    unplanned = [i for i in by_ms.get(None, []) if i["state"] == "open"]
    lines += ["", "### Not scheduled", ""]
    lines += [issue_line(i, links.get(i["number"], [])) for i in sorted(unplanned, key=lambda i: i["number"])] \
        or ["_Nothing waiting. New issues land here until they get a milestone._"]

    shipped = sorted((m for m in milestones if m["state"] == "closed"), key=lambda m: m["title"], reverse=True)
    if shipped:
        lines += ["", "### Released", ""]
        for m in shipped:
            lines += ["<details>", f"<summary>{m['title']}</summary>", "", *block(m, by_ms.get(m["number"], []))[1:],
                      "", "</details>"]
    return "\n".join(lines).strip() + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", "dexxfm/bookhopper"))
    ap.add_argument("--print", action="store_true", help="print the tracker instead of saving it")
    ap.add_argument("--create", action="store_true", help="create a tracker issue if none is open")
    args = ap.parse_args(argv)
    r = f"repos/{args.repo}"

    milestones = paged(f"{r}/milestones?state=all&per_page=100")
    issues = paged(f"{r}/issues?state=all&per_page=100")
    pulls = paged(f"{r}/pulls?state=all&per_page=100")
    body = build(milestones, issues, pulls)
    if args.print:
        print(body)
        return 0

    tracker = next((i for i in issues if "pull_request" not in i and i["state"] == "open"
                    and any(lb["name"] == LABEL for lb in i["labels"])), None)
    if tracker is None and not args.create:
        print("no open tracker issue: nothing to update (reopen it, or run with --create)")
    elif tracker is None:
        made = gh(f"{r}/issues", data={"title": TITLE, "body": body, "labels": [LABEL]})
        print(f"created tracker #{made['number']}")
    elif (tracker.get("body") or "").replace("\r\n", "\n") != body:
        gh(f"{r}/issues/{tracker['number']}", "-X", "PATCH", data={"body": body})
        print(f"updated tracker #{tracker['number']}")
    else:
        print(f"tracker #{tracker['number']} already up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
