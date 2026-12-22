/**
 * Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
 * SPDX-License-Identifier: MIT-0
 */

import * as path from "path";
import {
  aws_iam as iam,
  aws_lambda as lambda,
  aws_logs as logs,
  aws_s3 as s3,
  aws_stepfunctions as sfn,
  Duration,
  RemovalPolicy,
  Stack,
} from "aws-cdk-lib";
import {
  AccessLogFormat,
  EndpointType,
  LogGroupLogDestination,
  MethodLoggingLevel,
  ResponseType,
} from "aws-cdk-lib/aws-apigateway";
import { PolicyDocument } from "aws-cdk-lib/aws-iam";
import { NagSuppressions } from "cdk-nag";
import { Construct } from "constructs";
import {
  CreateBatchExecutionFunction,
  DownloadFileFunction,
  GetBatchExecutionFunction,
  ListBatchExecutionsFunction,
  UploadFileFunction,
} from "./api-handler-functions";
import { OpenApiRestApi } from "./open-api-rest-api";
import { getBranchPrefix } from "../../branch-prefix";
import { ApiPersistence } from "../api-persistence/api-persistence";
import { AttributeExtractionTaskFunction } from "../sfn-attributes-task/sfn-attributes-task";
import { ClassificationTaskFunction } from "../sfn-classification-task/sfn-classification-task";
import { GenerateProductFunction } from "../sfn-generate-product-task/sfn-generate-product-task";
import { MetaclassTaskFunction } from "../sfn-metaclass-task/sfn-metaclass-task";
import { UserIdentity } from "../user-identity/user-identity";

/**
 * Api construct props.
 */
export interface SmartProductOnboardingAPIProps {
  /**
   * Instance of the UserIdentity.
   */
  readonly userIdentity: UserIdentity;
  readonly inputBucket: s3.IBucket;
  readonly outputBucket: s3.IBucket;
  readonly persistenceLayer: ApiPersistence;
  readonly batchCategorizationMachine: sfn.IStateMachine;
  readonly ssmParameterPrefix: string;
  readonly configurationBucket: s3.IBucket;
  readonly wordEmbeddingsPolicy: iam.IManagedPolicy;
  readonly corsOrigin: string;
  readonly appConfigApplicationId?: string;
  readonly appConfigEnvironmentId?: string;
  readonly appConfigConfigurationProfileId?: string;
}

/**
 * The Smart Product Onboarding REST API and its Lambda functions.
 */
export class SmartProductOnboardingAPI extends Construct {
  /**
   * API instance
   */
  public readonly api: OpenApiRestApi;

  public readonly metaclassFunction: MetaclassTaskFunction;
  public readonly categorizeProductFunction: ClassificationTaskFunction;
  public readonly extractAttributesFunction: AttributeExtractionTaskFunction;
  public readonly generateProductFunction: lambda.IFunction;

  constructor(
    scope: Construct,
    id: string,
    props: SmartProductOnboardingAPIProps,
  ) {
    super(scope, id);

    const metaclassFunction = new MetaclassTaskFunction(
      this,
      "MetaclassFunction",
      {
        ssmParameterPrefix: props.ssmParameterPrefix,
        configBucket: props.configurationBucket,
        wordEmbeddingsPolicy: props.wordEmbeddingsPolicy,
        appConfigApplicationId: props.appConfigApplicationId,
        appConfigEnvironmentId: props.appConfigEnvironmentId,
        appConfigConfigurationProfileId: props.appConfigConfigurationProfileId,
        cmd: [
          "amzn_smart_product_onboarding_metaclasses.aws_lambda_apigw.handler",
        ],
        timeout: Duration.seconds(29),
      },
    );

    const categorizeProductFunction = new ClassificationTaskFunction(
      this,
      "CategorizeProductFunction",
      {
        ssmParameterPrefix: props.ssmParameterPrefix,
        configBucket: props.configurationBucket,
        appConfigApplicationId: props.appConfigApplicationId,
        appConfigEnvironmentId: props.appConfigEnvironmentId,
        appConfigConfigurationProfileId: props.appConfigConfigurationProfileId,
        cmd: [
          "amzn_smart_product_onboarding_product_categorization.aws_lambda.categorization_apigw.handler",
        ],
        timeout: Duration.seconds(29),
      },
    );

    const extractAttributesFunction = new AttributeExtractionTaskFunction(
      this,
      "ExtractAttributesFunction",
      {
        ssmParameterPrefix: props.ssmParameterPrefix,
        configBucket: props.configurationBucket,
        appConfigApplicationId: props.appConfigApplicationId,
        appConfigEnvironmentId: props.appConfigEnvironmentId,
        appConfigConfigurationProfileId: props.appConfigConfigurationProfileId,
        cmd: [
          "amzn_smart_product_onboarding_product_categorization.aws_lambda.attribute_extraction_apigw.handler",
        ],
        timeout: Duration.seconds(29),
      },
    );

    // The website uploads the product images through uploadFile, which writes them under uploads/.
    const generateProductFunction = new GenerateProductFunction(
      this,
      "GenerateProductFunction",
      {
        imagesBucket: props.inputBucket,
        imageKeyPattern: "uploads/*",
        cmd: [
          "amzn_smart_product_onboarding_product_categorization.aws_lambda.generate_product_apigw.handler",
        ],
        timeout: Duration.seconds(30),
        appConfigApplicationId: props.appConfigApplicationId,
        appConfigEnvironmentId: props.appConfigEnvironmentId,
        appConfigConfigurationProfileId: props.appConfigConfigurationProfileId,
      },
    );

    this.metaclassFunction = metaclassFunction;
    this.categorizeProductFunction = categorizeProductFunction;
    this.extractAttributesFunction = extractAttributesFunction;
    this.generateProductFunction = generateProductFunction;

    const createBatchExecutionFunction = new CreateBatchExecutionFunction(
      this,
      "CreateBatchExecutionFunction",
      {
        environment: {
          INPUT_BUCKET_NAME: props.inputBucket.bucketName,
          CATEGORIZATION_MACHINE:
            props.batchCategorizationMachine.stateMachineArn,
          SESSION_TABLE: props.persistenceLayer.sessionTable.tableName,
        },
      },
    );
    props.inputBucket.grantRead(createBatchExecutionFunction);
    props.batchCategorizationMachine.grantStartExecution(
      createBatchExecutionFunction,
    );
    props.persistenceLayer.sessionTable.grantReadWriteData(
      createBatchExecutionFunction,
    );

    const listBatchExecutionsFunction = new ListBatchExecutionsFunction(
      this,
      "ListBatchExecutionsFunction",
      {
        environment: {
          SESSION_TABLE: props.persistenceLayer.sessionTable.tableName,
          CREATED_AT_INDEX_NAME: props.persistenceLayer.createdAtIndexName,
        },
      },
    );
    props.persistenceLayer.sessionTable.grantReadData(
      listBatchExecutionsFunction,
    );

    const getBatchExecutionFunction = new GetBatchExecutionFunction(
      this,
      "GetBatchExecutionFunction",
      {
        environment: {
          SESSION_TABLE: props.persistenceLayer.sessionTable.tableName,
        },
      },
    );
    props.persistenceLayer.sessionTable.grantReadData(
      getBatchExecutionFunction,
    );
    props.batchCategorizationMachine.grantRead(getBatchExecutionFunction);

    const downloadFileFunction = new DownloadFileFunction(
      this,
      "DownloadFileFunction",
      {
        environment: {
          OUTPUT_BUCKET_NAME: props.outputBucket.bucketName,
        },
      },
    );
    props.outputBucket.grantRead(downloadFileFunction);

    const uploadFileFunction = new UploadFileFunction(
      this,
      "UploadFileFunction",
      {
        environment: {
          INPUT_BUCKET_NAME: props.inputBucket.bucketName,
        },
      },
    );
    props.inputBucket.grantWrite(uploadFileFunction, "uploads/*");

    for (const fn of [
      createBatchExecutionFunction,
      listBatchExecutionsFunction,
      getBatchExecutionFunction,
      uploadFileFunction,
      downloadFileFunction,
    ]) {
      NagSuppressions.addResourceSuppressions(
        fn,
        [
          {
            id: "AwsSolutions-IAM4",
            reason:
              "Lambda Basic Execution Managed Policy used to expedite development.",
          },
          {
            id: "AwsSolutions-IAM5",
            reason:
              "This policy has wildcards to read and objects from a specific S3 bucket.",
          },
        ],
        true,
      );
    }

    const accessLogs = new logs.LogGroup(this, "AccessLogs", {
      retention: logs.RetentionDays.ONE_MONTH,
      // Branch environments are destroyed with their stack; the demo keeps its access logs.
      removalPolicy:
        getBranchPrefix(Stack.of(this).node) === ""
          ? RemovalPolicy.RETAIN
          : RemovalPolicy.DESTROY,
    });

    this.api = new OpenApiRestApi(this, id, {
      specPath: path.resolve(
        __dirname,
        "..",
        "..",
        "..",
        "..",
        "api/model/.api.json",
      ),
      userPool: props.userIdentity.userPool,
      authorizerId: "CognitoUserPool",
      corsOrigin: props.corsOrigin,
      corsAllowMethods: ["GET", "POST"],
      endpointTypes: [EndpointType.REGIONAL],
      integrations: {
        metaclass: metaclassFunction,
        categorizeProduct: categorizeProductFunction,
        extractAttributes: extractAttributesFunction,
        generateProduct: generateProductFunction,
        createBatchExecution: createBatchExecutionFunction,
        listBatchExecutions: listBatchExecutionsFunction,
        getBatchExecution: getBatchExecutionFunction,
        downloadFile: downloadFileFunction,
        uploadFile: uploadFileFunction,
      },
      policy: new PolicyDocument({}),
      deployOptions: {
        accessLogDestination: new LogGroupLogDestination(accessLogs),
        accessLogFormat: AccessLogFormat.clf(),
        loggingLevel: MethodLoggingLevel.INFO,
      },
    });
    // Keep the log group's existing logical ID so deployed stacks update it in place.
    (accessLogs.node.defaultChild as logs.CfnLogGroup).overrideLogicalId(
      "ApiAccessLogs02C2A02B",
    );
    this.api.api.addGatewayResponse("Default4XX", {
      responseHeaders: {
        "Access-Control-Allow-Origin": `'${props.corsOrigin}'`,
        "Access-Control-Allow-Headers": "'*'",
      },
      type: ResponseType.DEFAULT_4XX,
    });
    this.api.api.addGatewayResponse("Default5XX", {
      responseHeaders: {
        "Access-Control-Allow-Origin": `'${props.corsOrigin}'`,
        "Access-Control-Allow-Headers": "'*'",
      },
      type: ResponseType.DEFAULT_5XX,
    });

    for (const resource of [
      createBatchExecutionFunction,
      listBatchExecutionsFunction,
      getBatchExecutionFunction,
      downloadFileFunction,
      uploadFileFunction,
    ]) {
      NagSuppressions.addResourceSuppressions(
        resource,
        [
          {
            id: "AwsSolutions-L1",
            reason:
              "Uses the latest generally available Lambda runtime (Python 3.14). cdk-nag compares against the newest runtime defined in aws-cdk-lib, which is a public preview runtime (Python 3.15) not supported for production workloads.",
          },
          {
            id: "AwsSolutions-IAM5",
            reason:
              "This role uses wildcards to allow retrieval of Step Functions execution results and other resources to expedite development. Consider further limiting on Production environment (Path to Production)",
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
}
