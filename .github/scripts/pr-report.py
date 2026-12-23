# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Show a branch environment run on its pull request: a commit status and one sticky comment.

branch-env.yml runs from the default branch (workflow_run, workflow_dispatch), so GitHub does not attach the run to
the PR's checks. This posts the result back. It reads only the GitHub API and builds every message from validated
literals, numbers and the run URL; nothing AWS returned is echoed, so no account ID or ARN can reach the PR.

usage: pr-report.py status  --sha 40HEX --state pending|success|failure|error --description TEXT
       pr-report.py comment --pr N --env pr-N --result RESULT [--passed N] [--failed N] [--sha 40HEX]
       (reads GH_TOKEN, GITHUB_REPOSITORY, GITHUB_SERVER_URL, GITHUB_RUN_ID)
"""

import argparse
import json
import os
import re
import sys
import urllib.request

API = os.getenv("GITHUB_API_URL", "https://api.github.com")
CONTEXT = "branch-env / deploy+e2e"
MARKER = "<!-- branch-env-report -->"
STATES = {"pending", "success", "failure", "error"}
RESULTS = {
    "success": "✅ deployed, configured and tested",
    "failure": "❌ failed",
    "cancelled": "⚪ cancelled",
    "not-deployed": "⚪ not deployed: the PR closed or its head moved on",
}
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
ENV_RE = re.compile(r"^pr-[1-9][0-9]{0,6}$")
SAFE_TEXT = re.compile(r"^[A-Za-z0-9 .,:;/()<>+_'-]{1,140}$")


def gh(method: str, path: str, body=None):
    req = urllib.request.Request(
        API + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={
            "Authorization": f"Bearer {os.environ['GH_TOKEN']}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "spo-pr-report",
        },
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read()
    return json.loads(data) if data else {}


def run_url() -> str:
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    run_id = os.environ["GITHUB_RUN_ID"]
    if not run_id.isdigit():
        raise ValueError("GITHUB_RUN_ID must be numeric")
    return f"{server}/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{run_id}"


def set_status(repo: str, sha: str, state: str, description: str, call=gh) -> dict:
    if not SHA_RE.match(sha or ""):
        raise ValueError("sha must be 40 lowercase hex characters")
    if state not in STATES:
        raise ValueError(f"state must be one of {sorted(STATES)}")
    if not SAFE_TEXT.match(description or ""):
        raise ValueError("description must be short plain text")
    body = {"state": state, "context": CONTEXT, "description": description, "target_url": run_url()}
    return call("POST", f"/repos/{repo}/statuses/{sha}", body)


def comment_body(env: str, result: str, passed: str = "", failed: str = "", sha: str = "") -> str:
    if not ENV_RE.match(env or ""):
        raise ValueError("env must look like pr-<n>")
    if result not in RESULTS:
        raise ValueError(f"result must be one of {sorted(RESULTS)}")
    lines = [MARKER, f"### Branch environment `{env}`: {RESULTS[result]}", ""]
    if SHA_RE.match(sha or ""):
        lines.append(f"Commit `{sha}`.")
    if passed.isdigit() or failed.isdigit():
        lines.append(f"e2e: {int(passed or 0)} passed, {int(failed or 0)} failed.")
    else:
        lines.append("e2e: did not run.")
    lines += [f"[Run]({run_url()})", "", "_This comment is updated in place on each branch environment run._"]
    return "\n".join(lines)


def upsert_comment(repo: str, pr: str, body: str, call=gh) -> dict:
    if not re.fullmatch(r"[1-9][0-9]{0,6}", str(pr)):
        raise ValueError("invalid PR number")
    page = 1
    while True:
        comments = call("GET", f"/repos/{repo}/issues/{pr}/comments?per_page=100&page={page}")
        for c in comments:
            if MARKER in (c.get("body") or "") and (c.get("user") or {}).get("login") == "github-actions[bot]":
                return call("PATCH", f"/repos/{repo}/issues/comments/{int(c['id'])}", {"body": body})
        if len(comments) < 100:
            return call("POST", f"/repos/{repo}/issues/{pr}/comments", {"body": body})
        page += 1


def main(argv=None, call=gh) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("status")
    s.add_argument("--sha", required=True)
    s.add_argument("--state", required=True)
    s.add_argument("--description", required=True)
    c = sub.add_parser("comment")
    c.add_argument("--pr", required=True)
    c.add_argument("--env", required=True)
    c.add_argument("--result", required=True)
    c.add_argument("--passed", default="")
    c.add_argument("--failed", default="")
    c.add_argument("--sha", default="")
    args = ap.parse_args(argv)
    repo = os.environ["GITHUB_REPOSITORY"]
    try:
        if args.cmd == "status":
            set_status(repo, args.sha, args.state, args.description, call)
        else:
            upsert_comment(repo, args.pr, comment_body(args.env, args.result, args.passed, args.failed, args.sha), call)
    except ValueError as e:
        print(f"pr-report: refused: {e}", file=sys.stderr)
        return 1
    print(f"pr-report: {args.cmd} posted")
    return 0


if __name__ == "__main__":
    sys.exit(main())
