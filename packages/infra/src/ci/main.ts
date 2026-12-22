/**
 * Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
 * SPDX-License-Identifier: MIT-0
 */

// CDK app for the CI identity stack. A person deploys it once per account;
// see documentation/cicd-bootstrap.md. CI never runs this app.

import { App, Aspects } from "aws-cdk-lib";
import { AwsSolutionsChecks } from "cdk-nag";
import { CiIdentityStack } from "./ci-identity-stack";

const app = new App();
Aspects.of(app).add(new AwsSolutionsChecks());

new CiIdentityStack(app, "smart-product-onboarding-ci-identity", {
  env: {
    account: process.env.CDK_DEFAULT_ACCOUNT,
    region: "us-east-1",
  },
  budgetNotificationEmail: app.node.tryGetContext("budgetNotificationEmail"),
  description:
    "GitHub Actions OIDC provider, deploy roles and cost budget for smart-product-onboarding CI/CD",
});

app.synth();
