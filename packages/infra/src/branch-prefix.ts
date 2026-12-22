/**
 * Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
 * SPDX-License-Identifier: MIT-0
 */

import { Tags } from "aws-cdk-lib";
import { IConstruct, Node } from "constructs";

const DEFAULT_BRANCH_NAME = "mainline";

/**
 * Prefix for resource names when deploying a branch other than the default one.
 *
 * Returns "" when the BRANCH environment variable is unset or names the default
 * branch (the `defaultBranchName` context value, or "mainline"). Otherwise
 * returns BRANCH with every character other than letters, digits and "-"
 * replaced by "-", followed by "-".
 */
export function getBranchPrefix(node: Node): string {
  const branch = process.env.BRANCH;
  const defaultBranch =
    node.tryGetContext("defaultBranchName") || DEFAULT_BRANCH_NAME;
  if (!branch || branch === defaultBranch) {
    return "";
  }
  return branch.replace(/[^a-zA-Z0-9-]/g, "-") + "-";
}

/**
 * Tags every resource under `scope`. `spo:env`, `spo:pr` and `pace:lifecycle`
 * are functional: the branch environment reaper selects stacks by them. Branch
 * environments carry `spo:env=pr-<n>`, `spo:pr=<n>` and `pace:lifecycle=ephemeral`;
 * the demo carries `spo:env=demo`.
 *
 * `owner`, `purpose` and `pace:review-date` come from the `owner`, `purpose` and
 * `reviewDate` context values (`-c owner=...`) and are added only when set.
 */
export function applyEnvTags(scope: IConstruct, branchPrefix: string): void {
  const tags = Tags.of(scope);
  for (const [tag, key] of [
    ["owner", "owner"],
    ["purpose", "purpose"],
    ["pace:review-date", "reviewDate"],
  ]) {
    const value = scope.node.tryGetContext(key);
    if (value) {
      tags.add(tag, String(value));
    }
  }
  if (branchPrefix === "") {
    tags.add("spo:env", "demo");
    return;
  }
  const env = branchPrefix.slice(0, -1);
  tags.add("pace:lifecycle", "ephemeral");
  tags.add("spo:env", env);
  const pr = /^pr-(\d+)$/.exec(env);
  if (pr) {
    tags.add("spo:pr", pr[1]);
  }
}
