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
 * Tags every resource under `scope`. `cicd:env` and `cicd:pr` are functional: the
 * branch environment reaper selects stacks by them. Branch environments carry
 * `cicd:env=pr-<n>` and `cicd:pr=<n>`; the demo carries `cicd:env=demo`.
 *
 * `owner` and `purpose` come from the context values of the same names
 * (`-c owner=...`) and are added only when set.
 */
export function applyEnvTags(scope: IConstruct, branchPrefix: string): void {
  const tags = Tags.of(scope);
  for (const [tag, key] of [
    ["owner", "owner"],
    ["purpose", "purpose"],
  ]) {
    const value = scope.node.tryGetContext(key);
    if (value) {
      tags.add(tag, String(value));
    }
  }
  if (branchPrefix === "") {
    tags.add("cicd:env", "demo");
    return;
  }
  const env = branchPrefix.slice(0, -1);
  tags.add("cicd:env", env);
  const pr = /^pr-(\d+)$/.exec(env);
  if (pr) {
    tags.add("cicd:pr", pr[1]);
  }
}
