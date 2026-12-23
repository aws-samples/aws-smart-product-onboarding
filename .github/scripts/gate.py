# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Decide whether a pull request may deploy a branch environment without a human approval.

Runs from the default branch with no AWS credentials. It reads the GitHub API only and never checks out
PR code. trusted = the PR head lives in this repository (not a fork) AND the author has admin or write
permission (the collaborators API reports the maintain role as "write"). Bots are never trusted.
It also pins the 40-hex head SHA the caller asked for to the PR's current head.

usage: gate.py --repo OWNER/NAME --pr N --sha 40HEX     (reads GH_TOKEN, writes GITHUB_OUTPUT when set)
exit:  0 decision made (trusted may be false); 1 refused (bad input, PR not open, stale SHA)
"""

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

API = os.getenv("GITHUB_API_URL", "https://api.github.com")
ALLOWED_PERMISSIONS = {"admin", "write"}
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
ENV_NO_REVIEW = "branch-env-auto"
ENV_APPROVAL = "branch-env-approval"
REASONS = [
    "the PR head is not in this repository (fork)",
    "the author is a bot",
    "permission lookup for the author failed",
    "the author needs write or admin permission",
    "same-repository PR by a user with write or admin permission",
]


def gh_get(path: str):
    req = urllib.request.Request(
        API + path,
        headers={
            "Authorization": f"Bearer {os.environ['GH_TOKEN']}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "spo-gate",
        },
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read())


def decide(repo: str, pr_number: str, sha: str, get=gh_get) -> dict:
    """Return the gate outputs. Raises ValueError when the request must be refused."""
    if not REPO_RE.match(repo or ""):
        raise ValueError(f"invalid repository '{repo}'")
    if not re.fullmatch(r"[1-9][0-9]{0,6}", str(pr_number)):
        raise ValueError(f"invalid PR number '{pr_number}'")
    if not SHA_RE.match(sha or ""):
        raise ValueError("head sha must be 40 lowercase hex characters")
    pr = get(f"/repos/{repo}/pulls/{pr_number}")
    if pr.get("state") != "open":
        raise ValueError(f"PR {pr_number} is not open")
    head = pr["head"]["sha"]
    if head != sha:
        raise ValueError(f"PR {pr_number} head is {head}, not {sha}")

    user = pr["user"]["login"]
    same_repo = ((pr["head"].get("repo") or {}).get("full_name") or "").lower() == repo.lower()
    is_bot = pr["user"].get("type") == "Bot" or user.endswith("[bot]")
    permission, reason = "", ""
    if not same_repo:
        reason = "the PR head is not in this repository (fork)"
    elif is_bot:
        reason = "the author is a bot"
    else:
        try:
            permission = get(f"/repos/{repo}/collaborators/{urllib.parse.quote(user, safe='')}/permission").get("permission", "")
        except urllib.error.HTTPError as e:
            reason = "permission lookup for the author failed"  # fail closed
        else:
            if permission not in ALLOWED_PERMISSIONS:
                reason = "the author needs write or admin permission"
    trusted = not reason
    return {
        "trusted": str(trusted).lower(),
        "environment": ENV_NO_REVIEW if trusted else ENV_APPROVAL,
        "head_sha": sha,  # validated 40-hex and equal to the PR head
        "pr": str(int(pr_number)),
        "reason": reason or "same-repository PR by a user with write or admin permission",
    }


def render(out: dict) -> list[str]:
    """Output lines built only from literals and re-validated inputs, so nothing from an API response is echoed."""
    trusted = out["trusted"] == "true"
    reasons = [r for r in REASONS if r == out["reason"]]
    return [
        "trusted=" + ("true" if trusted else "false"),
        "environment=" + (ENV_NO_REVIEW if trusted else ENV_APPROVAL),
        "head_sha=" + "".join(c for c in out["head_sha"] if c in "0123456789abcdef"),
        "pr=" + str(int(out["pr"])),
        "reason=" + (reasons[0] if reasons else "unknown"),
    ]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--pr", required=True)
    ap.add_argument("--sha", required=True)
    args = ap.parse_args(argv)
    try:
        out = decide(args.repo, args.pr, args.sha)
    except (ValueError, urllib.error.HTTPError) as e:
        print(f"gate: refused: {e}", file=sys.stderr)
        return 1
    lines = render(out)
    print("\n".join(lines))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
