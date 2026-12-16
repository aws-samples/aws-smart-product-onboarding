/*
 * Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
 * SPDX-License-Identifier: MIT-0
 */

import path from "path";
import {
  ArnFormat,
  aws_ecr_assets as ecr_assets,
  aws_iam as iam,
  aws_lambda as lambda,
  aws_s3 as s3,
  Duration,
  Stack,
} from "aws-cdk-lib";
import { NagSuppressions } from "cdk-nag";
import { Construct } from "constructs";

export interface AttributeExtractionTaskFunctionProps {
  configBucket: s3.IBucket;
  ssmParameterPrefix: string;
  appConfigApplicationId?: string;
  appConfigEnvironmentId?: string;
  appConfigConfigurationProfileId?: string;
  cmd?: string[];
  timeout?: Duration;
}

export class AttributeExtractionTaskFunction
  extends lambda.DockerImageFunction
{
  constructor(
    scope: Construct,
    id: string,
    props: AttributeExtractionTaskFunctionProps,
  ) {
    super(scope, id, {
      code: lambda.DockerImageCode.fromImageAsset(
        path.resolve(
          __dirname,
          "..",
          "..",
          "..",
          "..",
          "smart-product-onboarding",
        ),
        {
          platform: ecr_assets.Platform.LINUX_ARM64,
          cmd: props.cmd
            ? props.cmd
            : [
                "amzn_smart_product_onboarding_product_categorization.aws_lambda.attribute_extraction.handler",
              ],
        },
      ),
      environment: {
        CONFIG_BUCKET_NAME: props.configBucket.bucketName,
        CONFIG_PATHS_PARAM: props.ssmParameterPrefix + "/CategorizationConfig",
        BEDROCK_MODEL_ID: "global.anthropic.claude-sonnet-5-5",
        ...(props.appConfigApplicationId && {
          APPCONFIG_APPLICATION_ID: props.appConfigApplicationId,
        }),
        ...(props.appConfigEnvironmentId && {
          APPCONFIG_ENVIRONMENT_ID: props.appConfigEnvironmentId,
        }),
        ...(props.appConfigConfigurationProfileId && {
          APPCONFIG_CONFIGURATION_PROFILE_ID:
            props.appConfigConfigurationProfileId,
        }),
      },
      timeout: props.timeout ? props.timeout : Duration.minutes(2),
      reservedConcurrentExecutions: 40,
      memorySize: 512,
      architecture: lambda.Architecture.ARM_64,
    });

    const bedrockXacctRole: string | undefined =
      scope.node.tryGetContext("BEDROCK_XACCT_ROLE");
    if (bedrockXacctRole) {
      this.addToRolePolicy(
        new iam.PolicyStatement({
          actions: ["sts:AssumeRole"],
          resources: [bedrockXacctRole],
        }),
      );
      this.addEnvironment("BEDROCK_XACCT_ROLE", bedrockXacctRole);
    }

    this.role?.addToPrincipalPolicy(
      new iam.PolicyStatement({
        actions: ["bedrock:ListFoundationModels", "bedrock:InvokeModel"],
        resources: [
          Stack.of(this).formatArn({
            service: "bedrock",
            resource: "inference-profile",
            resourceName: "*.anthropic.claude-*",
            arnFormat: ArnFormat.SLASH_RESOURCE_NAME,
          }),
          Stack.of(this).formatArn({
            service: "bedrock",
            resource: "inference-profile",
            resourceName: "*.amazon.nova-*",
            arnFormat: ArnFormat.SLASH_RESOURCE_NAME,
          }),
          Stack.of(this).formatArn({
            service: "bedrock",
            resource: "foundation-model",
            resourceName: "anthropic.claude-*",
            arnFormat: ArnFormat.SLASH_RESOURCE_NAME,
            account: "",
            region: "*",
          }),
          Stack.of(this).formatArn({
            service: "bedrock",
            resource: "foundation-model",
            resourceName: "amazon.nova-*",
            arnFormat: ArnFormat.SLASH_RESOURCE_NAME,
            account: "",
            region: "*",
          }),
        ],
      }),
    );

    props.configBucket.grantRead(this);

    this.addToRolePolicy(
      new iam.PolicyStatement({
        actions: ["ssm:GetParameter"],
        resources: [
          Stack.of(this).formatArn({
            arnFormat: ArnFormat.SLASH_RESOURCE_NAME,
            service: "ssm",
            resource: "parameter",
            resourceName:
              props.ssmParameterPrefix.slice(1) + "/CategorizationConfig",
          }),
        ],
      }),
    );

    NagSuppressions.addResourceSuppressions(
      this,
      [
        {
          id: "AwsSolutions-IAM5",
          reason:
            "This role uses a wildcard resource to allow access to all objects in a specific bucket.",
        },
        {
          id: "AwsSolutions-IAM4",
          reason:
            "Using the AWSLambdaBasicExecutionRole Managed Policy to expedite development. Replace on Production environment (Path to Production)",
        },
      ],
      true,
    );
  }
}
