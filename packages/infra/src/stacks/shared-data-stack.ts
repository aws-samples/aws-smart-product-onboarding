/**
 * Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
 * SPDX-License-Identifier: MIT-0
 */

import {
  aws_s3 as s3,
  aws_ssm as ssm,
  CfnOutput,
  Duration,
  RemovalPolicy,
  Stack,
  StackProps,
  Tags,
} from "aws-cdk-lib";
import { NagSuppressions } from "cdk-nag";
import { Construct } from "constructs";
import { SecureBucket } from "../constructs/secure-bucket";

/** SSM parameter holding the name of the shared-data bucket. */
export const SHARED_DATA_BUCKET_PARAMETER =
  "/smart-product-onboarding/shared-data/bucket-name";

/** Key prefix under which category trees are stored: category-trees/<tree>/<file>. */
export const CATEGORY_TREES_PREFIX = "category-trees/";

/**
 * Account-level data shared by every deployment (main and PR branch
 * environments). Deploy it once per account and region; the application
 * stack never creates or deletes it.
 *
 * Add further account-level resources (for example the GitHub OIDC deploy
 * role) to this stack or to a sibling stack, not to the application stack.
 */
export class SharedDataStack extends Stack {
  public readonly bucket: s3.Bucket;

  constructor(scope: Construct, id: string, props?: StackProps) {
    super(scope, id, props);

    this.bucket = new SecureBucket(this, "SharedDataBucket", {
      encryption: s3.BucketEncryption.S3_MANAGED,
      removalPolicy: RemovalPolicy.RETAIN,
      // Keep current objects forever; only trim old versions.
      lifecycleRules: [
        {
          enabled: true,
          noncurrentVersionExpiration: Duration.days(90),
        },
      ],
    });
    NagSuppressions.addResourceSuppressions(this.bucket, [
      {
        id: "AwsSolutions-S1",
        reason:
          "The bucket holds category trees that can be re-downloaded from GS1; no customer data. Server access logs add a second bucket for no benefit.",
      },
    ]);

    new ssm.StringParameter(this, "BucketNameParameter", {
      parameterName: SHARED_DATA_BUCKET_PARAMETER,
      stringValue: this.bucket.bucketName,
      description:
        "Name of the shared-data S3 bucket (category trees under " +
        CATEGORY_TREES_PREFIX +
        ")",
    });

    new CfnOutput(this, "SharedDataBucketName", {
      value: this.bucket.bucketName,
    });

    Tags.of(this).add("owner", "aws-latam-pace");
    Tags.of(this).add("purpose", "smart-product-onboarding-shared-data");
    Tags.of(this).add("pace:lifecycle", "long-lived");
    Tags.of(this).add("pace:review-date", "2027-06-30");
  }
}
