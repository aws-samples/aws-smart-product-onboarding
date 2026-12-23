/**
 * Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
 * SPDX-License-Identifier: MIT-0
 */

import { readFileSync } from "fs";
import { join } from "path";
import { App, Aspects } from "aws-cdk-lib";
import { Annotations, Match, Template } from "aws-cdk-lib/assertions";
import { AwsSolutionsChecks } from "cdk-nag";
import { applyEnvTags, getBranchPrefix } from "../src/branch-prefix";
import { ApplicationStack } from "../src/stacks/application-stack";

const originalBranch = process.env.BRANCH;
afterEach(() => {
  if (originalBranch === undefined) {
    delete process.env.BRANCH;
  } else {
    process.env.BRANCH = originalBranch;
  }
});

function synth(
  branch: string | undefined,
  context: Record<string, string> = {},
) {
  if (branch === undefined) {
    delete process.env.BRANCH;
  } else {
    process.env.BRANCH = branch;
  }
  const app = new App({
    context: {
      wordVectorsUrl: "https://testurl",
      owner: "fake-owner",
      purpose: "fake-purpose",
      ...context,
    },
  });
  Aspects.of(app).add(new AwsSolutionsChecks());
  const prefix = getBranchPrefix(app.node);
  const stack = new ApplicationStack(app, prefix + "smart-product-onboarding");
  applyEnvTags(app, prefix);
  return { stack, template: Template.fromStack(stack) };
}

test("cdk.json makes main the default branch", () => {
  const cdk = JSON.parse(
    readFileSync(join(__dirname, "..", "cdk.json"), "utf8"),
  );
  expect(cdk.context.defaultBranchName).toBe("main");
  process.env.BRANCH = "main";
  const app = new App({ context: cdk.context });
  expect(getBranchPrefix(app.node)).toBe("");
});

describe("branch environment pr-999999", () => {
  const { stack, template } = synth("pr-999999");

  test("named resources stay within their length limits", () => {
    const machines = template.findResources("AWS::StepFunctions::StateMachine");
    const names = Object.values(machines).map(
      (m) => m.Properties.StateMachineName as string,
    );
    expect(names.length).toBeGreaterThan(0); // positive control
    for (const name of names) {
      expect(name.length).toBeLessThanOrEqual(80);
    }
    // The WAF ACL name is `${stackName}-${id}-${addr}`; the address is a 32 character hash at most.
    const acls = template.findResources("AWS::WAFv2::WebACL");
    expect(Object.keys(acls).length).toBeGreaterThan(0); // positive control
    for (const acl of Object.values(acls)) {
      const name = JSON.stringify(acl.Properties.Name);
      expect(name).toContain(stack.stackName);
    }
    expect(stack.stackName).toBe("pr-999999-smart-product-onboarding");
    for (const acl of Object.values(acls)) {
      const raw = acl.Properties.Name;
      if (typeof raw === "string") {
        expect(raw.length).toBeLessThanOrEqual(128);
      }
    }
  });

  test("AppConfig names carry the branch prefix, so they do not collide with the demo's", () => {
    // The first branch deploy (pr-174) failed: AppConfig application names are unique per account.
    template.hasResourceProperties("AWS::AppConfig::Application", {
      Name: "pr-999999-SmartProductOnboarding",
    });
    template.hasResourceProperties("AWS::AppConfig::DeploymentStrategy", {
      Name: "pr-999999-SmartProductOnboarding-instant",
    });
  });

  test("buckets are emptied and the log group is deleted with the stack", () => {
    const buckets = template.findResources("AWS::S3::Bucket");
    expect(Object.keys(buckets).length).toBe(4);
    template.resourceCountIs("Custom::S3AutoDeleteObjects", 4);
    const logGroups = template.findResources("AWS::Logs::LogGroup", {
      Properties: { RetentionInDays: 30 },
    });
    expect(logGroups.ApiAccessLogs02C2A02B.DeletionPolicy).toBe("Delete");
  });

  test("has no unsuppressed cdk-nag errors", () => {
    const errors = Annotations.fromStack(stack).findError(
      "*",
      Match.stringLikeRegexp("AwsSolutions-.*"),
    );
    expect(errors.map((e) => e.entry.data)).toHaveLength(0);
  });

  test("tags identify the environment and the PR", () => {
    const tagged = template.findResources("AWS::S3::Bucket");
    const tags = Object.values(tagged)[0].Properties.Tags as {
      Key: string;
      Value: string;
    }[];
    const byKey = Object.fromEntries(tags.map((t) => [t.Key, t.Value]));
    expect(byKey).toMatchObject({
      owner: "fake-owner",
      "cicd:env": "pr-999999",
      "cicd:pr": "999999",
    });
    expect(byKey.purpose).toBe("fake-purpose");
    expect(Object.keys(byKey).filter((k) => k.startsWith("pace:"))).toEqual([]);
  });
});

describe("demo environment", () => {
  const { template } = synth(undefined);

  test("keeps its AppConfig names (renaming would replace the resources)", () => {
    template.hasResourceProperties("AWS::AppConfig::Application", {
      Name: "SmartProductOnboarding",
    });
    template.hasResourceProperties("AWS::AppConfig::DeploymentStrategy", {
      Name: "SmartProductOnboarding-instant",
    });
  });

  test("keeps buckets and the access log group on destroy", () => {
    template.resourceCountIs("Custom::S3AutoDeleteObjects", 0);
    const logGroups = template.findResources("AWS::Logs::LogGroup");
    expect(logGroups.ApiAccessLogs02C2A02B.DeletionPolicy).toBe("Retain");
  });

  test("is tagged as the demo, without a PR tag", () => {
    const bucket = Object.values(template.findResources("AWS::S3::Bucket"))[0];
    const byKey = Object.fromEntries(
      (bucket.Properties.Tags as { Key: string; Value: string }[]).map((t) => [
        t.Key,
        t.Value,
      ]),
    );
    expect(byKey["cicd:env"]).toBe("demo");
    expect(byKey["cicd:pr"]).toBeUndefined();
  });

  test("Cognito self sign-up stays off", () => {
    template.hasResourceProperties("AWS::Cognito::UserPool", {
      AdminCreateUserConfig: { AllowAdminCreateUserOnly: true },
    });
  });

  test("does not create the shared word embeddings table", () => {
    const tables = [
      ...Object.values(template.findResources("AWS::DynamoDB::Table")),
      ...Object.values(template.findResources("AWS::DynamoDB::GlobalTable")),
    ];
    expect(tables.length).toBeGreaterThan(0); // positive control
    for (const table of tables) {
      expect(String(table.Properties.TableName ?? "")).not.toMatch(
        /english_vectors/,
      );
    }
  });

  test("outputs what CI needs", () => {
    for (const name of [
      "SSMParameterPrefix",
      "ConfigurationBucket",
      "ApiUrl",
      "UserPool",
      "UserPoolClient",
    ]) {
      expect(template.toJSON().Outputs[name]).toBeDefined();
    }
  });

  test("grants nothing on the shared table by default", () => {
    expect(JSON.stringify(template.toJSON())).not.toContain(
      "SharedWordEmbeddingsTable",
    );
  });
});

test("sharedWordEmbeddingsTable context grants read on that table", () => {
  const { template } = synth(undefined, {
    sharedWordEmbeddingsTable: "SmartProductOnboarding-english_vectors",
  });
  template.hasResourceProperties("AWS::IAM::ManagedPolicy", {
    PolicyDocument: {
      Statement: Match.arrayWith([
        Match.objectLike({
          Sid: "SharedWordEmbeddingsTable",
          Action: Match.arrayWith([
            "dynamodb:GetItem",
            "dynamodb:BatchGetItem",
          ]),
          Resource: Match.objectLike({
            "Fn::Join": Match.anyValue(),
          }),
        }),
      ]),
    },
  });
  expect(JSON.stringify(template.toJSON())).toContain(
    "table/SmartProductOnboarding-english_vectors",
  );
});

test("owner and purpose tags are only added when set in context", () => {
  const { template } = synth(undefined, { owner: "", purpose: "" });
  const bucket = Object.values(template.findResources("AWS::S3::Bucket"))[0];
  const keys = (bucket.Properties.Tags as { Key: string }[]).map((t) => t.Key);
  expect(keys).toContain("cicd:env"); // positive control
  expect(keys).not.toContain("owner");
  expect(keys).not.toContain("purpose");
});
