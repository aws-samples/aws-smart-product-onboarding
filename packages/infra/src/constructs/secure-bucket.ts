/*
 * Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
 * SPDX-License-Identifier: MIT-0
 */

import { aws_s3 as s3, Duration, RemovalPolicy, Stack } from "aws-cdk-lib";
import { Construct } from "constructs";
import { getBranchPrefix } from "../branch-prefix";

export class SecureBucket extends s3.Bucket {
  constructor(scope: Construct, id: string, props: s3.BucketProps) {
    // Branch environments are torn down with `cdk destroy`, which cannot delete a non-empty bucket.
    const branchEnv = getBranchPrefix(Stack.of(scope).node) !== "";
    super(scope, id, {
      versioned: true,
      serverAccessLogsPrefix: "logs/",
      removalPolicy: RemovalPolicy.DESTROY,
      autoDeleteObjects: branchEnv,
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      enforceSSL: true,
      lifecycleRules: [
        {
          enabled: true,
          expiration: Duration.days(90),
        },
      ],
      objectOwnership: s3.ObjectOwnership.BUCKET_OWNER_PREFERRED,
      ...props,
    });
  }
}
