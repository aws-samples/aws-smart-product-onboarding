# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Refuse a NEW branch environment when MAX_ENVS (20) already exist. An update of an existing pr-<n> is allowed.

Counts every stack in the account tagged cicd:env=pr-*, whatever its name or cicd:repo, because the cap protects
account-wide quotas (every state CloudFormation lists, so a stack being deleted still counts).

usage: capacity.py --pr N [--max 20]     (AWS credentials from the environment; writes GITHUB_OUTPUT when set)
exit:  0 allowed; 1 refused (at capacity)
"""

import argparse
import os
import sys

import reap

MAX_ENVS = 20


def check(stacks, pr: int, max_envs: int = MAX_ENVS) -> dict:
    envs = {s["StackName"] for s in stacks if reap._tags(s).get(reap.TAG_ENV, "").startswith("pr-")}
    exists = f"pr-{pr}-smart-product-onboarding" in envs
    allowed = exists or len(envs) < max_envs
    return {"count": str(len(envs)), "exists": str(exists).lower(), "allowed": str(allowed).lower(), "max": str(max_envs)}


def main(argv=None, aws=reap.run_aws) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pr", type=int, required=True)
    ap.add_argument("--max", type=int, default=MAX_ENVS)
    args = ap.parse_args(argv)
    if args.pr < 1:
        print("capacity: --pr must be a positive integer", file=sys.stderr)
        return 2
    out = check(reap.list_stacks(aws), args.pr, args.max)
    lines = [f"{k}={v}" for k, v in out.items()]
    print("\n".join(lines))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write("\n".join(lines) + "\n")
    if out["allowed"] != "true":
        print(f"capacity: {out['count']} branch environments exist (max {args.max}); close a PR or wait for the reaper", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
