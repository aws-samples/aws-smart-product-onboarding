# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Reap branch environments (stacks) whose pull request is closed or older than a TTL.

Runs from the default branch on a schedule. It never deploys and never runs PR code.

Safety model, ported from the FdA reap-orphan-envs.sh:
  - plan-only unless armed (REAP_ARMED=1 or --armed). Arm after watching real cycles.
  - only stack names matching ^pr-[0-9]+-smart-product-onboarding$ are considered, so the demo and the
    shared stacks are never enumerated and a diffing bug cannot reach them.
  - round-trip guard: tags cicd:env and cicd:pr must both agree with the number in the stack name, and
    cicd:repo must name this repository, so a stack another repository deployed into the account is never reaped.
  - REAP_MAX (default 5): more candidates than that means the listing is wrong, so act on nothing.
  - the SSM parameter <SSMParameterPrefix>/CategorizationConfig is deleted only after its stack is gone, and only
    when the SSMParameterPrefix stack output names this environment (pr-<n> as a whole path token).

usage: reap.py [--armed | --plan-only] [--ttl-days N] [--repo OWNER/NAME] [--pr N]
       --pr N considers only stack pr-N-smart-product-onboarding (teardown after PR close), with the same
       guards; it still refuses when PR N is open.
       reads GH_TOKEN and AWS credentials from the environment (aws CLI), GITHUB_REPOSITORY as default repo.
exit:  0 ok; 1 guard refusal or a failed deletion; 2 usage
"""

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

STACK_RE = re.compile(r"^pr-([0-9]+)-smart-product-onboarding$")
DEFAULT_TTL_DAYS = 14
DEFAULT_MAX = 5
PARAM_NAME = "CategorizationConfig"
DELETE_ATTEMPTS = 4
SETTLE_SECONDS = 120  # S3 server access log delivery is best effort and usually lands within minutes
# Tag contract shared with the deploy workflow and packages/infra/src/branch-prefix.ts.
TAG_REPO, TAG_ENV, TAG_PR = "cicd:repo", "cicd:env", "cicd:pr"


ARN_RE = re.compile(r"arn:aws[a-z-]*:[^\s\"',]*")
ACCOUNT_RE = re.compile(r"(?<![0-9])[0-9]{12}(?![0-9])")


def mask(text: str) -> str:
    """The logs are public: hide ARNs and account IDs before printing anything AWS returned."""
    return ACCOUNT_RE.sub("************", ARN_RE.sub("arn:***", text or ""))


def run_aws(*args: str) -> dict:
    proc = subprocess.run(["aws", *args, "--output", "json"], capture_output=True, text=True)
    if proc.returncode != 0:
        print(f"reap: aws {' '.join(args[:2])} exited {proc.returncode}: {mask(proc.stderr.strip())}", file=sys.stderr)
        raise subprocess.CalledProcessError(proc.returncode, ["aws", *args[:2]], proc.stdout, proc.stderr)
    return json.loads(proc.stdout) if proc.stdout.strip() else {}


def describe_stack(name: str, aws=run_aws) -> list[dict]:
    """The named stack, or [] when it does not exist (a destroy for a PR that never had an environment)."""
    try:
        return aws("cloudformation", "describe-stacks", "--stack-name", name).get("Stacks", [])
    except subprocess.CalledProcessError as e:
        if "does not exist" in (e.stderr or ""):
            return []
        raise


def open_pr_numbers(repo: str) -> set[int]:
    """Numbers of all open PRs. Raises on any failure: an empty answer from a broken listing must not look real."""
    numbers, page = set(), 1
    while True:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/pulls?state=open&per_page=100&page={page}",
            headers={"Authorization": f"Bearer {os.environ['GH_TOKEN']}", "Accept": "application/vnd.github+json",
                     "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "spo-reap"},
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            items = json.loads(resp.read())
        numbers.update(p["number"] for p in items)
        if len(items) < 100:
            return numbers
        page += 1


def list_stacks(aws=run_aws) -> list[dict]:
    stacks, token = [], None
    while True:
        resp = aws("cloudformation", "describe-stacks", *(["--starting-token", token] if token else []))
        stacks += resp.get("Stacks", [])
        token = resp.get("NextToken")
        if not token:
            return stacks


def _tags(stack: dict) -> dict:
    return {t["Key"]: t["Value"] for t in stack.get("Tags", [])}


def _output(stack: dict, key: str) -> str:
    return next((o["OutputValue"] for o in stack.get("Outputs", []) if o["OutputKey"] == key), "")


def plan(stacks, open_prs, now, repo, ttl_days=DEFAULT_TTL_DAYS):
    """Return (reap, refused, kept). reap: [{name, pr, reason, ssm_prefix}]; refused/kept: [(name, why)]."""
    reap, refused, kept = [], [], []
    for s in stacks:
        name = s["StackName"]
        m = STACK_RE.match(name)
        if not m:
            continue  # never enumerated: demo, shared and anything else
        n = int(m.group(1))
        tags = _tags(s)
        if tags.get(TAG_ENV) != f"pr-{n}" or tags.get(TAG_PR) != str(n):
            refused.append((name, f"round-trip guard: tags {TAG_ENV}={tags.get(TAG_ENV)!r} {TAG_PR}={tags.get(TAG_PR)!r} do not match name"))
            continue
        if tags.get(TAG_REPO) != repo:
            refused.append((name, f"round-trip guard: tag {TAG_REPO}={tags.get(TAG_REPO)!r} is not {repo!r}"))
            continue
        created = s["CreationTime"]
        created = dt.datetime.fromisoformat(created.replace("Z", "+00:00")) if isinstance(created, str) else created
        if n not in open_prs:
            reason = "PR is closed"
        elif now - created > dt.timedelta(days=ttl_days):
            reason = f"older than {ttl_days} days"
        else:
            kept.append((name, "PR open and within TTL"))
            continue
        reap.append({"name": name, "pr": n, "reason": reason, "ssm_prefix": _output(s, "SSMParameterPrefix")})
    return reap, refused, kept


def param_name(prefix: str, pr: int) -> str | None:
    """The parameter to delete, or None when the prefix does not clearly belong to this environment."""
    if not prefix.startswith("/") or not re.search(rf"(?<![0-9A-Za-z])pr-{pr}(?![0-9A-Za-z])", prefix):
        return None
    return prefix.rstrip("/") + "/" + PARAM_NAME


def failed_buckets(name: str, aws=run_aws) -> list[str]:
    """Buckets of this stack that failed to delete.

    CloudFormation names a generated bucket after the stack, truncating the stack name to fit
    (pr-175-smart-product-onbo-configurationbucket...), so only the pr-<n>- prefix is checked, on top of the bucket
    being one of this stack's own resources.
    """
    m = STACK_RE.match(name)
    if not m:
        return []
    prefix = f"pr-{m.group(1)}-smart-product-onbo"
    resources = aws("cloudformation", "describe-stack-resources", "--stack-name", name).get("StackResources", [])
    return [
        r["PhysicalResourceId"]
        for r in resources
        if r.get("ResourceType") == "AWS::S3::Bucket"
        and r.get("ResourceStatus") == "DELETE_FAILED"
        and (r.get("PhysicalResourceId") or "").startswith(prefix)
    ]


def empty_bucket(bucket: str, aws=run_aws, rounds: int = 50) -> int:
    """Delete every object version and delete marker in the bucket, 1000 at a time. Returns how many it deleted."""
    deleted = 0
    for _ in range(rounds):
        page = aws("s3api", "list-object-versions", "--bucket", bucket, "--max-items", "1000")
        objects = [{"Key": v["Key"], "VersionId": v["VersionId"]} for v in page.get("Versions") or []]
        objects += [{"Key": m["Key"], "VersionId": m["VersionId"]} for m in page.get("DeleteMarkers") or []]
        if not objects:
            return deleted
        aws("s3api", "delete-objects", "--bucket", bucket, "--delete", json.dumps({"Objects": objects, "Quiet": True}))
        deleted += len(objects)
    raise RuntimeError(f"{bucket} still has objects after {rounds} rounds")


def delete_stack(name: str, aws=run_aws, log=print, sleep=time.sleep) -> bool:
    """Delete the stack, and recover from the one failure seen in practice.

    S3 delivers server access logs late, so a log can land in the logs bucket after its autoDeleteObjects custom
    resource emptied it, and CloudFormation then fails to delete the non-empty bucket. Then: wait for delivery to
    settle, empty this stack's failed buckets, and delete again. Any other failure is returned as is.
    """
    for attempt in range(1, DELETE_ATTEMPTS + 1):
        try:
            aws("cloudformation", "delete-stack", "--stack-name", name)
            aws("cloudformation", "wait", "stack-delete-complete", "--stack-name", name)
            return True
        except subprocess.CalledProcessError as e:
            buckets = failed_buckets(name, aws) if attempt < DELETE_ATTEMPTS else []
            if not buckets:
                log(f"reap: FAILED to delete {name} (attempt {attempt}): {e}")
                return False
            log(f"reap: {name}: buckets not empty after delete attempt {attempt}: {buckets}; "
                f"waiting {SETTLE_SECONDS}s for log delivery, then emptying them and deleting again")
            sleep(SETTLE_SECONDS)
            for bucket in buckets:
                log(f"reap: emptied {bucket}: {empty_bucket(bucket, aws)} object versions")
    return False


def execute(item, aws=run_aws, log=print, sleep=time.sleep) -> bool:
    name = item["name"]
    if not delete_stack(name, aws, log, sleep):
        return False
    p = param_name(item["ssm_prefix"], item["pr"])
    if p is None:
        log(f"reap: {name} deleted; no parameter deleted (SSMParameterPrefix output {item['ssm_prefix']!r} does not name pr-{item['pr']})")
    else:
        try:
            aws("ssm", "delete-parameter", "--name", p)
            log(f"reap: deleted parameter {p}")
        except subprocess.CalledProcessError as e:
            if "ParameterNotFound" not in (e.stderr or ""):
                log(f"reap: FAILED to delete parameter {p}: {e}")
                return False
    return True


def main(argv=None, aws=run_aws, prs=open_pr_numbers, now=None, log=print, sleep=time.sleep) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--armed", action="store_true")
    ap.add_argument("--plan-only", action="store_true")
    ap.add_argument("--ttl-days", type=int, default=DEFAULT_TTL_DAYS)
    ap.add_argument("--pr", type=int, help="only reap the environment of this PR")
    ap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    args = ap.parse_args(argv)
    if not args.repo:
        print("reap: --repo or GITHUB_REPOSITORY required", file=sys.stderr)
        return 2
    armed = (args.armed or os.environ.get("REAP_ARMED") == "1") and not args.plan_only
    limit = int(os.environ.get("REAP_MAX", DEFAULT_MAX))
    if args.pr is not None:
        if args.pr < 1:
            print("reap: --pr must be a positive integer", file=sys.stderr)
            return 2
        name = f"pr-{args.pr}-smart-product-onboarding"
        stacks = [s for s in describe_stack(name, aws) if s["StackName"] == name]
        if not stacks:
            log(f"reap: no stack for PR {args.pr}; nothing to do")
            return 0
    else:
        stacks = list_stacks(aws)
    reap, refused, kept = plan(stacks, prs(args.repo), now or dt.datetime.now(dt.timezone.utc), args.repo, args.ttl_days)
    for name, why in kept:
        log(f"reap: keep {name}: {why}")
    for name, why in refused:
        log(f"reap: REFUSED {name}: {why}")
    for r in reap:
        log(f"reap: {'DELETE' if armed else 'would delete'} {r['name']}: {r['reason']}")
    if len(reap) > limit:
        log(f"reap: {len(reap)} candidates exceeds REAP_MAX={limit}; a listing fault is likelier than a leak, acting on nothing")
        return 1
    failed = 0
    if armed:
        failed = sum(not execute(r, aws, log, sleep) for r in reap)
    log(f"reap: mode={'armed' if armed else 'plan-only'} candidates={len(reap)} refused={len(refused)} failed={failed}")
    return 1 if refused or failed else 0


if __name__ == "__main__":
    sys.exit(main())
