## Getting started

This package is the AWS CDK app for the accelerator. `src/main.ts` creates the app, adds the
[cdk-nag](https://github.com/cdklabs/cdk-nag) `AwsSolutionsChecks` rules, and defines the application stack.

Run these from the repository root:

```shell
pnpm exec nx run @aws-samples/smart-product-onboarding-infra:synth   # build all packages and synthesize
pnpm exec nx run @aws-samples/smart-product-onboarding-infra:test    # unit tests, including the cdk-nag check
pnpm exec nx run @aws-samples/smart-product-onboarding-infra:deploy  # deploy to the account and region in your environment
```

When the `BRANCH` environment variable is set to a branch other than the default branch (`mainline`, or the
`defaultBranchName` context value), the stack name and SSM parameter paths get a prefix based on the branch name.
`cdk.json` sets `defaultBranchName` to `main`, so `BRANCH=main` (or unset) deploys the unprefixed demo stack. CI uses
`BRANCH=pr-<number>` for per-PR environments. In branch mode the buckets are emptied on destroy (`autoDeleteObjects`)
and the API access log group is deleted with the stack, so `cdk destroy` leaves nothing behind. Branch environments are tagged `cicd:env=pr-<n>` and `cicd:pr=<n>`, and the demo `cicd:env=demo`; the
branch environment reaper relies on these. The context values `owner` and `purpose` add the `owner` and `purpose` tags
when set, for example `-c owner=<alias>`. They have no defaults. The stack adds no `pace:*` tags. The contract is `cicd:env`, `cicd:pr` and `cicd:repo=<owner>/<name>`; the stack sets the first two, and the
deploy-env action adds `cicd:repo` at deploy time from `github.repository`.

Set the context value `sharedWordEmbeddingsTable` (for example `SmartProductOnboarding-english_vectors`) to grant the
functions read access to that shared table from the stack itself. Unset, the notebook edits the policy as before.
CI reads `ApiUrl`, `ConfigurationBucket`, `UserPool`, `UserPoolClient` and `SSMParameterPrefix` from the stack outputs.
