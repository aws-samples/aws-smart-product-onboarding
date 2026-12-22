/**
 * Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
 * SPDX-License-Identifier: MIT-0
 */

import { App, Aspects } from "aws-cdk-lib";
import { Annotations, Match, Template } from "aws-cdk-lib/assertions";
import { AwsSolutionsChecks } from "cdk-nag";
import {
  SHARED_DATA_BUCKET_PARAMETER,
  SharedDataStack,
} from "../src/stacks/shared-data-stack";

function build() {
  const app = new App();
  Aspects.of(app).add(new AwsSolutionsChecks());
  const stack = new SharedDataStack(app, "shared");
  app.synth();
  return stack;
}

test("No unsuppressed Errors", () => {
  const errors = Annotations.fromStack(build()).findError(
    "*",
    Match.stringLikeRegexp("AwsSolutions-.*"),
  );
  expect(errors.map((e) => e.entry.data)).toHaveLength(0);
});

test("Bucket is private, encrypted, versioned and retained", () => {
  const template = Template.fromStack(build());
  template.hasResource("AWS::S3::Bucket", {
    DeletionPolicy: "Retain",
    UpdateReplacePolicy: "Retain",
    Properties: {
      VersioningConfiguration: { Status: "Enabled" },
      PublicAccessBlockConfiguration: {
        BlockPublicAcls: true,
        BlockPublicPolicy: true,
        IgnorePublicAcls: true,
        RestrictPublicBuckets: true,
      },
      BucketEncryption: Match.objectLike({}),
    },
  });
  // Current objects never expire.
  template.hasResourceProperties("AWS::S3::Bucket", {
    LifecycleConfiguration: {
      Rules: [
        Match.not(Match.objectLike({ ExpirationInDays: Match.anyValue() })),
      ],
    },
  });
});

test("Bucket name is published in SSM and tagged long-lived", () => {
  const template = Template.fromStack(build());
  template.hasResourceProperties("AWS::SSM::Parameter", {
    Name: SHARED_DATA_BUCKET_PARAMETER,
  });
  template.hasResourceProperties("AWS::S3::Bucket", {
    Tags: Match.arrayWith([
      { Key: "owner", Value: "aws-latam-pace" },
      { Key: "pace:lifecycle", Value: "long-lived" },
      { Key: "pace:review-date", Value: "2027-06-30" },
    ]),
  });
});
