# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Fetch a pull request's title, body, diff and changed files at a pinned head SHA, as data only.

Nothing fetched here is checked out, built or executed. The diff comes from the compare
endpoint pinned to base...head, so a push after the run started cannot change what is reviewed.

It also fetches what earlier rounds left on the pull request (memory.json): each lane's own last
review comment, the diff from the commit that review covered to this head, and the comments written
by people who can push to the repository.

usage: fetch_pr.py --repo OWNER/NAME --pr N --head-sha SHA --out DIR
"""

import argparse
import base64
import json
import pathlib
import re
import urllib.error

import github_api as gh
from command import parse_command

MAX_DIFF_BYTES = 400_000
MAX_FILE_BYTES = 100_000
MAX_TOTAL_FILE_BYTES = 600_000
SKIP_FILES = re.compile(r"(^|/)(pnpm-lock\.yaml|package-lock\.json|[^/]*\.lock)$")
SHA = re.compile(r"^[0-9a-f]{40}$")

MAX_EARLIER_REVIEW_CHARS = 40_000
MAX_DISCUSSION_CHARS = 40_000
MAX_SINCE_DIFF_BYTES = 200_000
BOT = "github-actions[bot]"
LANE_COMMENT = re.compile(r"^<!-- ai-review-lane:([a-z]+) -->")
REVIEWED_COMMIT = re.compile(r"^Commit `([0-9a-f]{40})` against base `([0-9a-f]{40})`", re.MULTILINE)
REVIEW_TEXT = re.compile(r"<details><summary>Review</summary>\n(.*)\n</details>", re.DOTALL)
WRITE_PERMISSIONS = {"admin", "write"}  # the collaborators API reports the maintain role as "write"


def select_files(files: list[dict]) -> list[dict]:
    """Decide which changed files to include in full; record why the others were left out."""
    out = []
    for f in files:
        entry = {"path": f["filename"], "status": f["status"], "included": False, "reason": ""}
        if f["status"] == "removed":
            entry["reason"] = "removed"
        elif SKIP_FILES.search(f["filename"]):
            entry["reason"] = "lock file"
        else:
            entry["included"] = True
        out.append(entry)
    return out


def earlier_reviews(issue_comments: list[dict]) -> dict:
    """Each lane's last published review: the commit it reviewed, the base it was against, and the text.

    Only the bot's own lane comments count, the same test post.py uses to replace them. A lane
    comment with no review text (no verdict, or a rejected block) leaves that lane without one.
    """
    out = {}
    for c in issue_comments:
        body = c.get("body") or ""
        lane = LANE_COMMENT.match(body)
        commit, text = REVIEWED_COMMIT.search(body), REVIEW_TEXT.search(body)
        if (c.get("user") or {}).get("login") == BOT and lane and commit and text:
            review = text.group(1).strip()
            if len(review) > MAX_EARLIER_REVIEW_CHARS:
                review = review[:MAX_EARLIER_REVIEW_CHARS] + "\n[earlier review cut]"
            out[lane.group(1)] = {"head_sha": commit.group(1), "base_sha": commit.group(2), "text": review}
    return out


def base_only_advanced(repo: str, earlier_base: str, base_sha: str) -> bool:
    """True when the base is the one the earlier review was against, or that base plus new commits.

    A retargeted pull request, or a rewritten base branch, changes which code counts as the base
    already having, so what an earlier review dropped on that ground no longer holds.
    """
    if earlier_base == base_sha:
        return True
    try:
        compare = gh.get(f"/repos/{repo}/compare/{earlier_base}...{base_sha}")
    except urllib.error.HTTPError:
        return False
    return (compare.get("merge_base_commit") or {}).get("sha") == earlier_base


def discussion(issue_comments: list[dict], review_comments: list[dict], reviews: list[dict], can_write) -> dict:
    """Comments by people who can push to the repository, oldest first, newest kept when over the limit.

    A fork author, a passer-by and every bot are left out: what reaches the reviewer as an answer
    to its findings comes only from people who could change the code themselves.
    """
    entries = []
    for kind, items in (("comment", issue_comments), ("line comment", review_comments), ("review", reviews)):
        for c in items:
            user, body = c.get("user") or {}, (c.get("body") or "").strip()
            # only a comment that is exactly the command is left out; a reply that mentions it is kept
            if not body or user.get("type") == "Bot" or parse_command(body)[0]:
                continue
            where = f"{c['path']}:{c.get('line') or c.get('original_line') or ''}" if c.get("path") else ""
            entries.append({"author": user.get("login", ""), "kind": kind, "where": where, "body": body,
                            "at": c.get("created_at") or c.get("submitted_at") or ""})
    entries = [e for e in entries if e["author"] and can_write(e["author"])]
    entries.sort(key=lambda e: e["at"])
    kept, total = [], 0
    for e in reversed(entries):
        room = MAX_DISCUSSION_CHARS - total
        if len(e["body"]) > room:
            if not kept:  # the newest comment alone is over the limit: keep its start, not nothing
                kept.append({**e, "body": e["body"][:room] + "\n[comment cut]"})
            break
        total += len(e["body"])
        kept.append(e)
    return {"comments": kept[::-1], "omitted": len(entries) - len(kept)}


def write_permission_lookup(repo: str):
    """Return can_write(login), asking the collaborators API once per login. A failed lookup is a no."""
    cache = {}

    def can_write(login: str) -> bool:
        if login not in cache:
            try:
                perm = gh.get(f"/repos/{repo}/collaborators/{gh.quote(login)}/permission")
                cache[login] = perm.get("permission") in WRITE_PERMISSIONS
            except urllib.error.HTTPError:
                cache[login] = False
        return cache[login]

    return can_write


def changes_since(repo: str, earlier_sha: str, head_sha: str) -> dict:
    """The diff from an earlier reviewed commit to this head, so "unchanged since" can be checked.

    The compare endpoint diffs from the two commits' merge base, so its diff is the whole change only
    when the head descends from the earlier commit. After a rebase, an amend or a force push it would
    leave out what the earlier commit had and the head lacks; that case is reported as unavailable.
    """
    if earlier_sha == head_sha:
        return {"status": "same"}
    path = f"/repos/{repo}/compare/{earlier_sha}...{head_sha}"
    try:
        if (gh.get(path).get("merge_base_commit") or {}).get("sha") != earlier_sha:
            return {"status": "unavailable"}  # the branch was rewritten since the earlier review
        diff = gh.get(path, accept="application/vnd.github.diff", raw=True)
    except urllib.error.HTTPError:
        return {"status": "unavailable"}  # the earlier commit is gone
    return {"status": "diff", "diff": diff[:MAX_SINCE_DIFF_BYTES].decode(errors="replace"),
            "truncated": len(diff) > MAX_SINCE_DIFF_BYTES}


def fetch_memory(repo: str, pr: int, head_sha: str, base_sha: str) -> dict:
    issue_comments = list(gh.paginate(f"/repos/{repo}/issues/{pr}/comments"))
    review_comments = list(gh.paginate(f"/repos/{repo}/pulls/{pr}/comments"))
    reviews = list(gh.paginate(f"/repos/{repo}/pulls/{pr}/reviews"))
    earlier = earlier_reviews(issue_comments)
    same_base = {b: base_only_advanced(repo, b, base_sha) for b in {e["base_sha"] for e in earlier.values()}}
    earlier = {lane: e for lane, e in earlier.items() if same_base[e["base_sha"]]}
    since = {sha: changes_since(repo, sha, head_sha) for sha in {e["head_sha"] for e in earlier.values()}}
    return {"earlier_reviews": earlier, "changes_since": since,
            "discussion": discussion(issue_comments, review_comments, reviews, write_permission_lookup(repo))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--pr", type=int, required=True)
    ap.add_argument("--head-sha", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    if not SHA.match(a.head_sha):
        raise SystemExit("head SHA must be 40 lowercase hex characters")

    out = pathlib.Path(a.out)
    (out / "files").mkdir(parents=True, exist_ok=True)
    pr = gh.get(f"/repos/{a.repo}/pulls/{a.pr}")
    base_sha = pr["base"]["sha"]
    meta = {
        "number": a.pr,
        "title": pr.get("title") or "",
        "body": pr.get("body") or "",
        "base_sha": base_sha,
        "head_sha": a.head_sha,
        "current_head_sha": pr["head"]["sha"],
        "head_repo": (pr["head"].get("repo") or {}).get("full_name", ""),
    }

    diff = gh.get(f"/repos/{a.repo}/compare/{base_sha}...{a.head_sha}", accept="application/vnd.github.diff", raw=True)
    meta["diff_truncated"] = len(diff) > MAX_DIFF_BYTES
    (out / "diff.patch").write_bytes(diff[:MAX_DIFF_BYTES])

    compare = gh.get(f"/repos/{a.repo}/compare/{base_sha}...{a.head_sha}")
    files = select_files(compare.get("files", []))
    total = 0
    for entry in files:
        if not entry["included"]:
            continue
        blob = gh.get(f"/repos/{a.repo}/contents/{gh.quote(entry['path'])}?ref={a.head_sha}")
        if blob.get("encoding") != "base64":
            # the contents API returns no inline content for files over 1 MB
            entry.update(included=False, reason=f"larger than {MAX_FILE_BYTES} bytes")
            continue
        data = base64.b64decode(blob.get("content", ""))
        if b"\0" in data[:8000]:
            entry.update(included=False, reason="binary")
        elif len(data) > MAX_FILE_BYTES:
            entry.update(included=False, reason=f"larger than {MAX_FILE_BYTES} bytes")
        elif total + len(data) > MAX_TOTAL_FILE_BYTES:
            entry.update(included=False, reason="total size limit reached")
        else:
            total += len(data)
            dest = (out / "files" / entry["path"]).resolve()
            if not dest.is_relative_to((out / "files").resolve()):
                entry.update(included=False, reason="unsafe path")
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
    meta["files"] = files
    (out / "pr.json").write_text(json.dumps(meta, indent=1))
    memory = fetch_memory(a.repo, a.pr, a.head_sha, base_sha)
    (out / "memory.json").write_text(json.dumps(memory, indent=1))
    print(f"fetched PR #{a.pr} at {a.head_sha}: {len(diff)} diff bytes, "
          f"{sum(f['included'] for f in files)}/{len(files)} files included, "
          f"{len(memory['earlier_reviews'])} earlier lane reviews, "
          f"{len(memory['discussion']['comments'])} comments")


if __name__ == "__main__":
    main()
