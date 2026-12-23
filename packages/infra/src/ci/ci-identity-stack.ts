/**
 * Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
 * SPDX-License-Identifier: MIT-0
 */

import {
  aws_budgets as budgets,
  aws_iam as iam,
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

/** GitHub repository whose workflows may assume the CI roles. */
export const GITHUB_REPOSITORY = "aws-samples/aws-smart-product-onboarding";

export const GITHUB_OIDC_HOST = "token.actions.githubusercontent.com";

/** The `job_workflow_ref` claim of a workflow file on main. */
export function mainWorkflowRef(file: string): string {
  return `${GITHUB_REPOSITORY}/.github/workflows/${file}@refs/heads/main`;
}

/** The only workflow file whose jobs may assume the demo role. */
export const DEMO_WORKFLOWS = ["demo-deploy.yml"];

/** The only workflow files whose jobs may assume the branch-env role. */
export const BRANCH_WORKFLOWS = [
  "branch-env.yml",
  "branch-env-destroy.yml",
  "branch-env-reaper.yml",
];

/** Shared word vectors table the configure script reads (created once, outside CDK). */
export const WORD_VECTORS_TABLE = "SmartProductOnboarding-english_vectors";

/** GitHub environment the demo deploy runs in. */
export const DEMO_ENVIRONMENT = "demo";

/** GitHub environments branch (per-PR) deploys run in. */
export const BRANCH_ENVIRONMENTS = ["branch-env-auto", "branch-env-approval"];

/** Default CDK bootstrap qualifier; both roles deploy through it. */
export const BOOTSTRAP_QUALIFIER = "hnb659fds";

/** Demo stack name (application stack with BRANCH unset). */
export const DEMO_STACK_NAME = "smart-product-onboarding";

/** Branch stacks are named pr-<number>-smart-product-onboarding. */
export const BRANCH_STACK_PATTERN = "pr-*-smart-product-onboarding";

/** SSM parameter written by the shared-data stack with its bucket name. */
export const SHARED_DATA_BUCKET_PARAMETER =
  "/smart-product-onboarding/shared-data/bucket-name";

export const MONTHLY_BUDGET_USD = 2000;

/** Key prefix under which category trees are stored: category-trees/<tree>/<file>. */
export const CATEGORY_TREES_PREFIX = "category-trees/";

export interface CiIdentityStackProps extends StackProps {
  /** Value of the `owner` tag (the people who own the account). */
  readonly owner: string;
  /** Numeric GitHub repository id (the `repository_id` OIDC claim). */
  readonly githubRepositoryId: string;
  /** Email that receives budget alerts. No subscriber is created when unset. */
  readonly budgetNotificationEmail?: string;
  /** ARN of an existing GitHub OIDC provider to use. Created when unset. */
  readonly githubOidcProviderArn?: string;
}

export function environmentSubject(environment: string): string {
  return `repo:${GITHUB_REPOSITORY}:environment:${environment}`;
}

/**
 * Account-level CI resources: the GitHub OIDC provider, one deploy role for
 * the demo environment and one for per-PR branch environments, the shared
 * category-tree bucket, and the account cost budget. A person deploys this
 * stack; no CI role may change it.
 */
export class CiIdentityStack extends Stack {
  public readonly sharedDataBucket: s3.Bucket;

  constructor(scope: Construct, id: string, props: CiIdentityStackProps) {
    super(scope, id, props);

    // IAM allows one provider per URL, so an account shared by several
    // blueprints reuses the provider another stack created.
    const provider = props.githubOidcProviderArn
      ? iam.OidcProviderNative.fromOidcProviderArn(
          this,
          "GitHubOidcProvider",
          props.githubOidcProviderArn,
        )
      : new iam.OidcProviderNative(this, "GitHubOidcProvider", {
          url: `https://${GITHUB_OIDC_HOST}`,
          clientIds: ["sts.amazonaws.com"],
        });

    this.sharedDataBucket = this.addSharedDataBucket();
    const sharedDataBucket = this.sharedDataBucket.bucketName;

    const demoRole = this.githubRole(
      "DemoDeployRole",
      provider,
      [environmentSubject(DEMO_ENVIRONMENT)],
      DEMO_WORKFLOWS,
      props.githubRepositoryId,
      "Assumed by GitHub Actions jobs in the demo environment (main only).",
    );
    this.grantCommon(demoRole, sharedDataBucket, {
      ssmPrefix: "ProductCategorization/*",
      stackNameCondition: { StringEquals: DEMO_STACK_NAME },
      configBucketPattern: `${DEMO_STACK_NAME}-configurationbucket*`,
    });
    // Demo parameters sit directly under /ProductCategorization/, which also
    // holds the branch prefixes; keep the demo role out of those.
    demoRole.addToPolicy(
      new iam.PolicyStatement({
        sid: "NoBranchParameters",
        effect: iam.Effect.DENY,
        actions: ["ssm:*"],
        resources: [
          `arn:${this.partition}:ssm:${this.region}:${this.account}:parameter/ProductCategorization/pr-*`,
        ],
      }),
    );

    const branchRole = this.githubRole(
      "BranchEnvDeployRole",
      provider,
      BRANCH_ENVIRONMENTS.map(environmentSubject),
      BRANCH_WORKFLOWS,
      props.githubRepositoryId,
      "Assumed by GitHub Actions jobs in the branch-env-auto and branch-env-approval environments.",
    );
    this.grantCommon(branchRole, sharedDataBucket, {
      ssmPrefix: "ProductCategorization/pr-*",
      stackNameCondition: { StringLike: BRANCH_STACK_PATTERN },
      configBucketPattern: `${BRANCH_STACK_PATTERN}-configurationbucket*`,
    });
    this.grantBranchTeardown(branchRole);

    this.addBudget(props.budgetNotificationEmail);

    new CfnOutput(this, "GitHubOidcProviderArn", {
      value: provider.oidcProviderArn,
    });
    new CfnOutput(this, "DemoDeployRoleArn", {
      value: demoRole.roleArn,
      description: "Store as the DEMO_ROLE_ARN secret of the demo environment",
    });
    new CfnOutput(this, "BranchEnvDeployRoleArn", {
      value: branchRole.roleArn,
      description:
        "Store as the BRANCH_ENV_ROLE_ARN secret of both branch environments",
    });

    new CfnOutput(this, "SharedDataBucketName", {
      value: this.sharedDataBucket.bucketName,
    });

    Tags.of(this).add("owner", props.owner);
    Tags.of(this).add("purpose", "smart-product-onboarding-ci-identity");
  }

  /**
   * Category trees (for example the GS1 GPC JSON) shared by the demo and
   * every branch environment. It outlives every application deployment.
   */
  private addSharedDataBucket(): s3.Bucket {
    const bucket = new SecureBucket(this, "SharedDataBucket", {
      encryption: s3.BucketEncryption.S3_MANAGED,
      removalPolicy: RemovalPolicy.RETAIN,
      // Keep current objects forever; only trim old versions.
      lifecycleRules: [
        { enabled: true, noncurrentVersionExpiration: Duration.days(90) },
      ],
    });
    NagSuppressions.addResourceSuppressions(bucket, [
      {
        id: "AwsSolutions-S1",
        reason:
          "The bucket holds category trees that can be re-downloaded from GS1; no customer data. Server access logs add a second bucket for no benefit.",
      },
    ]);
    new ssm.StringParameter(this, "SharedDataBucketParameter", {
      parameterName: SHARED_DATA_BUCKET_PARAMETER,
      stringValue: bucket.bucketName,
      description: `Name of the shared-data S3 bucket (category trees under ${CATEGORY_TREES_PREFIX})`,
    });
    return bucket;
  }

  private githubRole(
    id: string,
    provider: iam.IOidcProvider,
    subjects: string[],
    workflows: string[],
    repositoryId: string,
    description: string,
  ): iam.Role {
    return new iam.Role(this, id, {
      description,
      maxSessionDuration: Duration.hours(1),
      assumedBy: new iam.WebIdentityPrincipal(provider.oidcProviderArn, {
        StringEquals: {
          [`${GITHUB_OIDC_HOST}:aud`]: "sts.amazonaws.com",
          [`${GITHUB_OIDC_HOST}:sub`]: subjects,
          // Guards against a deleted repository's name being reused.
          [`${GITHUB_OIDC_HOST}:repository_id`]: repositoryId,
          // Only these workflow files on main. No credentialed job calls a
          // reusable workflow, so the claim names the file itself.
          [`${GITHUB_OIDC_HOST}:job_workflow_ref`]:
            workflows.map(mainWorkflowRef),
        },
      }),
    });
  }

  private grantCommon(
    role: iam.Role,
    sharedDataBucket: string,
    scope: {
      ssmPrefix: string;
      stackNameCondition: Record<string, string>;
      /** Configuration bucket names (CDK names them after the stack). */
      configBucketPattern: string;
    },
  ): void {
    const { account, region, partition } = this;

    // The reaper and the capacity check list stacks, and configure reads the
    // SSMParameterPrefix output. A listing has no narrower resource.
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: "DescribeStacks",
        actions: ["cloudformation:DescribeStacks"],
        resources: ["*"],
      }),
    );
    // Configure checks the shared word vectors table and reads from it.
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: "WordVectorsTableRead",
        actions: ["dynamodb:DescribeTable", "dynamodb:BatchGetItem"],
        resources: [
          `arn:${partition}:dynamodb:${region}:${account}:table/${WORD_VECTORS_TABLE}`,
        ],
      }),
    );
    // Configure uploads its files to the environment's own bucket.
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: "ConfigurationBucketWrite",
        actions: [
          "s3:PutObject",
          "s3:GetObject",
          "s3:ListBucket",
          "s3:DeleteObject",
        ],
        resources: [
          `arn:${partition}:s3:::${scope.configBucketPattern}`,
          `arn:${partition}:s3:::${scope.configBucketPattern}/*`,
        ],
      }),
    );
    const stackTagKey = "aws:ResourceTag/aws:cloudformation:stack-name";

    // CDK CLI deploys by assuming the bootstrap roles.
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: "AssumeCdkBootstrapRoles",
        actions: ["sts:AssumeRole", "sts:TagSession"],
        resources: [
          "deploy",
          "file-publishing",
          "image-publishing",
          "lookup",
        ].map(
          (kind) =>
            `arn:${partition}:iam::${account}:role/cdk-${BOOTSTRAP_QUALIFIER}-${kind}-role-${account}-${region}`,
        ),
      }),
    );
    // The configure step reads and writes the environment's own parameters.
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: "EnvironmentParameters",
        actions: [
          "ssm:GetParameter",
          "ssm:GetParameters",
          "ssm:GetParametersByPath",
          "ssm:PutParameter",
        ],
        resources: [
          `arn:${partition}:ssm:${region}:${account}:parameter/${scope.ssmPrefix}`,
        ],
      }),
    );
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: "SharedDataRead",
        actions: ["ssm:GetParameter"],
        resources: [
          `arn:${partition}:ssm:${region}:${account}:parameter/smart-product-onboarding/shared-data/*`,
        ],
      }),
    );
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: "SharedDataBucketRead",
        actions: ["s3:GetObject", "s3:ListBucket"],
        resources: [
          `arn:${partition}:s3:::${sharedDataBucket}`,
          `arn:${partition}:s3:::${sharedDataBucket}/*`,
        ],
      }),
    );
    // e2e tests create and remove their own users in the environment's pool.
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: "EnvironmentUserPoolTestUsers",
        actions: [
          "cognito-idp:AdminCreateUser",
          "cognito-idp:AdminDeleteUser",
          "cognito-idp:AdminGetUser",
          "cognito-idp:AdminSetUserPassword",
        ],
        resources: [
          `arn:${partition}:cognito-idp:${region}:${account}:userpool/*`,
        ],
        conditions: Object.fromEntries(
          Object.entries(scope.stackNameCondition).map(([op, value]) => [
            op,
            { [stackTagKey]: value },
          ]),
        ),
      }),
    );

    NagSuppressions.addResourceSuppressions(
      role,
      [
        {
          id: "AwsSolutions-IAM5",
          reason:
            "Wildcards are limited to this environment's SSM prefix, objects in the shared-data bucket, and user pools whose CloudFormation stack-name tag matches this environment.",
        },
      ],
      true,
    );
  }

  /**
   * reap.py deletes closed PRs' stacks (CloudFormation reuses each stack's
   * CDK execution role) and their CategorizationConfig parameter, which the
   * configure script creates outside the stack.
   */
  private grantBranchTeardown(role: iam.Role): void {
    const { account, region, partition } = this;
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: "DeleteBranchStacks",
        actions: ["cloudformation:DeleteStack"],
        resources: [
          `arn:${partition}:cloudformation:${region}:${account}:stack/${BRANCH_STACK_PATTERN}/*`,
        ],
      }),
    );
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: "PassExecutionRoleForDelete",
        actions: ["iam:PassRole"],
        resources: [
          `arn:${partition}:iam::${account}:role/cdk-${BOOTSTRAP_QUALIFIER}-cfn-exec-role-${account}-${region}`,
        ],
        conditions: {
          StringEquals: {
            "iam:PassedToService": "cloudformation.amazonaws.com",
          },
        },
      }),
    );
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: "DeleteBranchParameters",
        actions: ["ssm:DeleteParameter"],
        resources: [
          `arn:${partition}:ssm:${region}:${account}:parameter/ProductCategorization/pr-*`,
        ],
      }),
    );
  }

  private addBudget(email: string | undefined): void {
    const thresholds: Array<[string, number]> = [
      ["ACTUAL", 80],
      ["ACTUAL", 100],
      ["FORECASTED", 100],
    ];
    new budgets.CfnBudget(this, "MonthlyCostBudget", {
      budget: {
        // No fixed budgetName: changing the alerts replaces the budget, and a
        // replacement cannot reuse the old name.
        budgetType: "COST",
        timeUnit: "MONTHLY",
        budgetLimit: { amount: MONTHLY_BUDGET_USD, unit: "USD" },
      },
      notificationsWithSubscribers: email
        ? thresholds.map(([notificationType, threshold]) => ({
            notification: {
              notificationType,
              comparisonOperator: "GREATER_THAN",
              threshold,
              thresholdType: "PERCENTAGE",
            },
            subscribers: [{ subscriptionType: "EMAIL", address: email }],
          }))
        : undefined,
    });
  }
}
