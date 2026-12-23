# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Show a branch environment run on its pull request: one check run, and one sticky comment with the result.

branch-env.yml runs from the default branch (workflow_run, workflow_dispatch), so GitHub does not attach its jobs to
the PR's checks. This creates the check run "Branch env: deploy + e2e" on the PR head SHA and updates it in place;
a ruleset can require it. Every title, summary and comment is built here from validated literals, numbers and the
run URL, so nothing AWS returned (no account ID or ARN) reaches the PR.

usage: pr-report.py check   --sha 40HEX --kind KIND [--env pr-N] [--passed N] [--failed N]
       pr-report.py comment --pr N --env pr-N --kind RESULT [--passed N] [--failed N] [--sha 40HEX]
       pr-report.py docs-only --pr N        prints true when every changed file is *.md or under documentation/
       (reads GH_TOKEN, GITHUB_REPOSITORY, GITHUB_SERVER_URL, GITHUB_RUN_ID)
"""

import argparse
import json
import os
import re
import sys
import urllib.parse
import urllib.request

API = os.getenv("GITHUB_API_URL", "https://api.github.com")
CHECK_NAME = "Branch env: deploy + e2e"
ACTIONS_APP = "github-actions"
MARKER = "<!-- branch-env-report -->"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
ENV_RE = re.compile(r"^pr-[1-9][0-9]{0,6}$")
PR_RE = re.compile(r"^[1-9][0-9]{0,6}$")
REFUSED_SUMMARY = (
    "This PR's author is not trusted for an automatic deploy (a fork, or no write permission). A maintainer must "
    "comment `/deploy-env <full head sha>` on the PR, or use **Run workflow** on the Branch environment workflow "
    "with the PR number and head SHA. Until then this required check stays unsatisfied."
)
# kind -> (status, conclusion, title); {env} is filled in
KINDS = {
    "deploying": ("in_progress", None, "Deploying {env}"),
    "approval": ("in_progress", None, "Waiting for a maintainer to approve the deploy of {env} in branch-env-approval"),
    "refused": ("completed", "action_required", "A maintainer must start the branch environment"),
    "docs-only": ("completed", "success", "No deployable change: only docs changed"),
    "success": ("completed", "success", "{env} deployed, configured and tested"),
    "failure": ("completed", "failure", "{env} deploy, configure or e2e failed"),
    "cancelled": ("completed", "cancelled", "{env} deploy cancelled"),
    "not-deployed": ("completed", "cancelled", "Not deployed: the PR closed or its head moved on"),
}
COMMENT_RESULTS = {
    "success": "✅ deployed, configured and tested",
    "failure": "❌ failed",
    "cancelled": "⚪ cancelled",
    "not-deployed": "⚪ not deployed: the PR closed or its head moved on",
}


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


def e2e_line(passed: str, failed: str) -> str:
    if passed.isdigit() or failed.isdigit():
        return f"e2e: {int(passed or 0)} passed, {int(failed or 0)} failed."
    return "e2e: did not run."


def check_payload(kind: str, env: str = "", passed: str = "", failed: str = "") -> dict:
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {sorted(KINDS)}")
    status, conclusion, title = KINDS[kind]
    if "{env}" in title and not ENV_RE.match(env or ""):
        raise ValueError("env must look like pr-<n>")
    title = title.format(env=env)
    if kind == "refused":
        summary = REFUSED_SUMMARY
    elif kind == "docs-only":
        summary = "Every changed file is Markdown or under `documentation/`, so there is nothing to deploy."
    elif conclusion is None:
        summary = f"Environment `{env}`. Follow the run for progress."
    else:
        summary = f"Environment `{env}`. {e2e_line(passed, failed)}"
    summary += f"\n\n[Run]({run_url()})"
    body = {
        "name": CHECK_NAME,
        "status": status,
        "details_url": run_url(),
        "output": {"title": title, "summary": summary},
    }
    if conclusion:
        body["conclusion"] = conclusion
    return body


def post_check(repo: str, sha: str, body: dict, call=gh) -> dict:
    """Create the check run on this SHA, or update the one this workflow already created there."""
    if not SHA_RE.match(sha or ""):
        raise ValueError("sha must be 40 lowercase hex characters")
    name = urllib.parse.quote(CHECK_NAME)
    runs = call("GET", f"/repos/{repo}/commits/{sha}/check-runs?check_name={name}&filter=latest").get("check_runs", [])
    ours = [r for r in runs if (r.get("app") or {}).get("slug") == ACTIONS_APP and r.get("name") == CHECK_NAME]
    if ours:
        return call("PATCH", f"/repos/{repo}/check-runs/{int(ours[0]['id'])}", body)
    return call("POST", f"/repos/{repo}/check-runs", {**body, "head_sha": sha})


def comment_body(env: str, kind: str, passed: str = "", failed: str = "", sha: str = "") -> str:
    if not ENV_RE.match(env or ""):
        raise ValueError("env must look like pr-<n>")
    if kind not in COMMENT_RESULTS:
        raise ValueError(f"result must be one of {sorted(COMMENT_RESULTS)}")
    lines = [MARKER, f"### Branch environment `{env}`: {COMMENT_RESULTS[kind]}", ""]
    if SHA_RE.match(sha or ""):
        lines.append(f"Commit `{sha}`.")
    lines += [e2e_line(passed, failed), f"[Run]({run_url()})", ""]
    lines.append("_This comment is updated in place on each branch environment run._")
    return "\n".join(lines)


def upsert_comment(repo: str, pr: str, body: str, call=gh) -> dict:
    if not PR_RE.match(str(pr)):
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


def is_docs(path: str) -> bool:
    return path.endswith(".md") or path.startswith("documentation/")


def docs_only(repo: str, pr: str, call=gh) -> bool:
    """True when the PR changes at least one file and every changed file (old and new name) is documentation."""
    if not PR_RE.match(str(pr)):
        raise ValueError("invalid PR number")
    paths, page = [], 1
    while True:
        files = call("GET", f"/repos/{repo}/pulls/{pr}/files?per_page=100&page={page}")
        for f in files:
            paths += [f["filename"]] + ([f["previous_filename"]] if f.get("previous_filename") else [])
        if len(files) < 100:
            break
        page += 1
    return bool(paths) and all(is_docs(p) for p in paths)


def main(argv=None, call=gh) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--sha", required=True)
    c.add_argument("--kind", required=True)
    for p in (c, m := sub.add_parser("comment")):
        p.add_argument("--env", default="")
        p.add_argument("--passed", default="")
        p.add_argument("--failed", default="")
    m.add_argument("--pr", required=True)
    m.add_argument("--kind", required=True)
    m.add_argument("--sha", default="")
    d = sub.add_parser("docs-only")
    d.add_argument("--pr", required=True)
    args = ap.parse_args(argv)
    repo = os.environ["GITHUB_REPOSITORY"]
    try:
        if args.cmd == "check":
            post_check(repo, args.sha, check_payload(args.kind, args.env, args.passed, args.failed), call)
        elif args.cmd == "comment":
            body = comment_body(args.env, args.kind, args.passed, args.failed, args.sha)
            upsert_comment(repo, args.pr, body, call)
        else:
            print("true" if docs_only(repo, args.pr, call) else "false")
            return 0
    except ValueError as e:
        print(f"pr-report: refused: {e}", file=sys.stderr)
        return 1
    print(f"pr-report: {args.cmd} posted", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
