/**
 * Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
 * SPDX-License-Identifier: MIT-0
 */

import { App, Aspects } from "aws-cdk-lib";
import { Annotations, Match, Template } from "aws-cdk-lib/assertions";
import { AwsSolutionsChecks } from "cdk-nag";
import { CiIdentityStack } from "../src/ci/ci-identity-stack";

const REPO = "repo:aws-samples/aws-smart-product-onboarding:environment:";

function synth(email?: string) {
  const app = new App();
  Aspects.of(app).add(new AwsSolutionsChecks());
  const stack = new CiIdentityStack(app, "ci", {
    env: { region: "us-east-1" },
    budgetNotificationEmail: email,
  });
  app.synth();
  return { stack, template: Template.fromStack(stack) };
}

type RoleResource = {
  Properties: {
    Description: string;
    MaxSessionDuration: number;
    AssumeRolePolicyDocument: { Statement: Array<Record<string, unknown>> };
  };
};

function roleByDescription(template: Template, text: string): RoleResource {
  const roles = Object.values(
    template.findResources("AWS::IAM::Role"),
  ) as RoleResource[];
  const matches = roles.filter((r) => r.Properties.Description.includes(text));
  expect(matches).toHaveLength(1);
  return matches[0];
}

describe("CiIdentityStack", () => {
  const { stack, template } = synth("alerts@example.com");

  test("creates the GitHub OIDC provider with the STS audience", () => {
    template.resourceCountIs("AWS::IAM::OIDCProvider", 1);
    template.hasResourceProperties("AWS::IAM::OIDCProvider", {
      Url: "https://token.actions.githubusercontent.com",
      ClientIdList: ["sts.amazonaws.com"],
    });
  });

  test.each([
    ["demo environment", [`${REPO}demo`]],
    [
      "branch-env-auto and branch-env-approval",
      [`${REPO}branch-env-auto`, `${REPO}branch-env-approval`],
    ],
  ])("role for %s trusts exactly its environments", (text, subjects) => {
    const role = roleByDescription(template, text);
    const statements = role.Properties.AssumeRolePolicyDocument.Statement;
    expect(statements).toHaveLength(1);
    expect(statements[0]).toMatchObject({
      Action: "sts:AssumeRoleWithWebIdentity",
      Effect: "Allow",
      Condition: {
        StringEquals: {
          "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
          "token.actions.githubusercontent.com:sub": subjects,
        },
      },
    });
    const condition = statements[0].Condition as Record<string, unknown>;
    expect(Object.keys(condition)).toEqual(["StringEquals"]);
    expect(JSON.stringify(condition)).not.toContain("*");
    expect(role.Properties.MaxSessionDuration).toBe(3600);
  });

  test("roles assume only the default bootstrap roles", () => {
    const policies = template.findResources("AWS::IAM::Policy");
    const assumeTargets = Object.values(policies).flatMap((p) =>
      (
        p.Properties.PolicyDocument.Statement as Array<{
          Sid: string;
          Resource: unknown;
        }>
      )
        .filter((s) => s.Sid === "AssumeCdkBootstrapRoles")
        .flatMap((s) => s.Resource as unknown[]),
    );
    expect(assumeTargets).toHaveLength(8);
    for (const target of assumeTargets) {
      expect(JSON.stringify(target)).toMatch(
        /role\/cdk-hnb659fds-(deploy|file-publishing|image-publishing|lookup)-role-/,
      );
    }
  });

  test("tags roles with owner, purpose, lifecycle and review date", () => {
    template.hasResourceProperties("AWS::IAM::Role", {
      Tags: Match.arrayWith([
        { Key: "owner", Value: "aws-latam-pace" },
        { Key: "pace:lifecycle", Value: "long-lived" },
        { Key: "pace:review-date", Value: Match.anyValue() },
        { Key: "purpose", Value: Match.anyValue() },
      ]),
    });
  });

  test("outputs both role ARNs", () => {
    template.hasOutput("DemoDeployRoleArn", {});
    template.hasOutput("BranchEnvDeployRoleArn", {});
  });

  test("budget alerts at 80% and 100% actual and 100% forecast", () => {
    template.hasResourceProperties("AWS::Budgets::Budget", {
      Budget: {
        BudgetType: "COST",
        TimeUnit: "MONTHLY",
        BudgetLimit: { Amount: 2000, Unit: "USD" },
      },
      NotificationsWithSubscribers: [
        ["ACTUAL", 80],
        ["ACTUAL", 100],
        ["FORECASTED", 100],
      ].map(([type, threshold]) => ({
        Notification: Match.objectLike({
          NotificationType: type,
          Threshold: threshold,
          ThresholdType: "PERCENTAGE",
        }),
        Subscribers: [
          { SubscriptionType: "EMAIL", Address: "alerts@example.com" },
        ],
      })),
    });
  });

  test("budget has no subscribers without an email", () => {
    const { template: noEmail } = synth();
    noEmail.hasResourceProperties("AWS::Budgets::Budget", {
      NotificationsWithSubscribers: Match.absent(),
    });
  });

  test("has no unsuppressed cdk-nag errors or warnings", () => {
    const findings = [
      ...Annotations.fromStack(stack).findError(
        "*",
        Match.stringLikeRegexp("AwsSolutions-.*"),
      ),
      ...Annotations.fromStack(stack).findWarning(
        "*",
        Match.stringLikeRegexp("AwsSolutions-.*"),
      ),
    ];
    expect(findings.map((f) => f.entry.data)).toEqual([]);
  });
});
