/**
 * Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
 * SPDX-License-Identifier: MIT-0
 */

import { App, Aspects } from "aws-cdk-lib";
import { AwsSolutionsChecks } from "cdk-nag";
import { SharedDataStack } from "./stacks/shared-data-stack";

// Deployed once per account, separately from the application stack (main.ts).
const app = new App();
Aspects.of(app).add(new AwsSolutionsChecks());

new SharedDataStack(app, "smart-product-onboarding-shared-data", {
  env: {
    account: process.env.CDK_DEFAULT_ACCOUNT,
    region: process.env.CDK_DEFAULT_REGION,
  },
  description:
    "Account-level data shared by all Smart Product Onboarding deployments (category trees).",
});

app.synth();
