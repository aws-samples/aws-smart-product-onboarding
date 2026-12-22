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

const OWNER = "aws-latam-pace";
const DEFAULT_REVIEW_DATE = "2027-06-30";

/**
 * Tags every resource under `scope` so the account's lifecycle rules and the
 * branch environment reaper can find them. The demo is long-lived; branch
 * environments are ephemeral and carry `spo:env=pr-<n>` and `spo:pr=<n>`.
 */
export function applyEnvTags(scope: IConstruct, branchPrefix: string): void {
  const tags = Tags.of(scope);
  const reviewDate =
    scope.node.tryGetContext("reviewDate") ?? DEFAULT_REVIEW_DATE;
  tags.add("owner", OWNER);
  tags.add("pace:review-date", reviewDate);
  if (branchPrefix === "") {
    tags.add("purpose", "smart-product-onboarding-demo");
    tags.add("pace:lifecycle", "long-lived");
    tags.add("spo:env", "demo");
    return;
  }
  const env = branchPrefix.slice(0, -1);
  tags.add("purpose", "smart-product-onboarding-branch-env");
  tags.add("pace:lifecycle", "ephemeral");
  tags.add("spo:env", env);
  const pr = /^pr-(\d+)$/.exec(env);
  if (pr) {
    tags.add("spo:pr", pr[1]);
  }
}
