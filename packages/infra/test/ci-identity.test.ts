/**
 * Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
 * SPDX-License-Identifier: MIT-0
 */

import { App, Aspects } from "aws-cdk-lib";
import { Annotations, Match, Template } from "aws-cdk-lib/assertions";
import { AwsSolutionsChecks } from "cdk-nag";
import { CiIdentityStack } from "../src/ci/ci-identity-stack";

const REPO = "repo:aws-samples/aws-smart-product-onboarding:environment:";

function synth(email?: string, githubOidcProviderArn?: string) {
  const app = new App();
  Aspects.of(app).add(new AwsSolutionsChecks());
  const stack = new CiIdentityStack(app, "ci", {
    env: { region: "us-east-1" },
    owner: "test-owner",
    githubRepositoryId: "123456",
    budgetNotificationEmail: email,
    githubOidcProviderArn,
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

  test("uses an existing OIDC provider when its ARN is given", () => {
    const arn =
      "arn:aws:iam::111111111111:oidc-provider/token.actions.githubusercontent.com";
    const { template: shared } = synth(undefined, arn);
    shared.resourceCountIs("AWS::IAM::OIDCProvider", 0);
    const principals = Object.values(
      shared.findResources("AWS::IAM::Role"),
    ).map(
      (r) =>
        (r as RoleResource).Properties.AssumeRolePolicyDocument.Statement[0]
          .Principal,
    );
    expect(principals).toEqual([{ Federated: arn }, { Federated: arn }]);
    shared.hasOutput("GitHubOidcProviderArn", { Value: arn });
  });

  const WF = "aws-samples/aws-smart-product-onboarding/.github/workflows/";
  test.each([
    [
      "demo environment",
      [`${REPO}demo`],
      [`${WF}demo-deploy.yml@refs/heads/main`],
    ],
    [
      "branch-env-auto and branch-env-approval",
      [`${REPO}branch-env-auto`, `${REPO}branch-env-approval`],
      [
        `${WF}branch-env.yml@refs/heads/main`,
        `${WF}branch-env-destroy.yml@refs/heads/main`,
        `${WF}branch-env-reaper.yml@refs/heads/main`,
      ],
    ],
  ])(
    "role for %s trusts exactly its environments and workflows",
    (text, subjects, workflows) => {
      const role = roleByDescription(template, text);
      const statements = role.Properties.AssumeRolePolicyDocument.Statement;
      expect(statements).toHaveLength(1);
      expect(statements[0]).toMatchObject({
        Action: "sts:AssumeRoleWithWebIdentity",
        Effect: "Allow",
      });
      // Exact match on the whole condition: no other keys or operators.
      expect(statements[0].Condition).toEqual({
        StringEquals: {
          "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
          "token.actions.githubusercontent.com:sub": subjects,
          "token.actions.githubusercontent.com:repository_id": "123456",
          "token.actions.githubusercontent.com:job_workflow_ref": workflows,
        },
      });
      const condition = statements[0].Condition as Record<string, unknown>;
      expect(JSON.stringify(condition.StringEquals)).not.toContain("*");
      expect(role.Properties.MaxSessionDuration).toBe(3600);
    },
  );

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

  test.each(["AWS::IAM::Role", "AWS::S3::Bucket"])(
    "tags %s with the owner passed in and no pace:* tags",
    (type) => {
      template.hasResourceProperties(type, {
        Tags: Match.arrayWith([
          { Key: "owner", Value: "test-owner" },
          { Key: "purpose", Value: Match.anyValue() },
        ]),
      });
      // pace:* tags belong to the account record, not to resources.
      for (const resource of Object.values(template.findResources(type))) {
        const tags = (resource.Properties.Tags ?? []) as Array<{ Key: string }>;
        expect(tags.length).toBeGreaterThan(0);
        expect(tags.filter((t) => t.Key.startsWith("pace:"))).toEqual([]);
      }
    },
  );

  test("shared-data bucket is private, encrypted, versioned and retained", () => {
    template.resourceCountIs("AWS::S3::Bucket", 1);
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
        // Current objects never expire; only old versions do.
        LifecycleConfiguration: {
          Rules: [
            Match.not(Match.objectLike({ ExpirationInDays: Match.anyValue() })),
          ],
        },
      },
    });
    template.hasResourceProperties("AWS::SSM::Parameter", {
      Name: "/smart-product-onboarding/shared-data/bucket-name",
    });
  });

  test("demo role is denied the branch parameters", () => {
    const denies = Object.values(template.findResources("AWS::IAM::Policy"))
      .flatMap(
        (p) =>
          p.Properties.PolicyDocument.Statement as Array<{
            Sid: string;
            Effect: string;
            Resource: unknown;
          }>,
      )
      .filter((s) => s.Sid === "NoBranchParameters");
    expect(denies).toHaveLength(1);
    expect(denies[0].Effect).toBe("Deny");
    expect(JSON.stringify(denies[0].Resource)).toContain(
      ":parameter/ProductCategorization/pr-*",
    );
  });

  test("both roles can read the shared-data bucket", () => {
    const policies = Object.values(
      template.findResources("AWS::IAM::Policy"),
    ).filter((p) =>
      (p.Properties.PolicyDocument.Statement as Array<{ Sid: string }>).some(
        (s) => s.Sid === "SharedDataBucketRead",
      ),
    );
    expect(policies).toHaveLength(2);
  });

  test("only the branch role may delete stacks and parameters", () => {
    const sids = (text: string) => {
      const role = Object.entries(
        template.findResources("AWS::IAM::Role"),
      ).find(([, r]) =>
        (r as RoleResource).Properties.Description.includes(text),
      )![0];
      return Object.values(template.findResources("AWS::IAM::Policy"))
        .filter((p) => JSON.stringify(p.Properties.Roles).includes(role))
        .flatMap((p) =>
          (p.Properties.PolicyDocument.Statement as Array<{ Sid: string }>).map(
            (s) => s.Sid,
          ),
        );
    };
    const teardown = [
      "DeleteBranchStacks",
      "PassExecutionRoleForDelete",
      "DeleteBranchParameters",
    ];
    const shared = [
      "DescribeStacks",
      "WordVectorsTableRead",
      "ConfigurationBucketWrite",
    ];
    const branch = sids("branch-env-auto and branch-env-approval");
    const demo = sids("demo environment");
    expect(branch).toEqual(expect.arrayContaining([...teardown, ...shared]));
    expect(demo).toEqual(expect.arrayContaining(shared));
    expect(demo.filter((s) => teardown.includes(s))).toEqual([]);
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
