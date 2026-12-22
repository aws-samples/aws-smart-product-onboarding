# CI/CD bootstrap: GitHub OIDC identity stack

The GitHub Actions workflows deploy with short-lived credentials from GitHub's
OIDC provider. Nothing here stores AWS keys in GitHub.

The stack `smart-product-onboarding-ci-identity` (`packages/infra/src/ci/`) holds
the account-level CI resources. **A person with account admin deploys it. No CI
role can change it.** It is a separate CDK app with its own entry point, so the
application synth and deploy targets never include it.

## What the stack creates

| Resource | Purpose |
|---|---|
| IAM OIDC provider `token.actions.githubusercontent.com` | Audience `sts.amazonaws.com` |
| Demo deploy role (output `DemoDeployRoleArn`) | Trusts only `repo:aws-samples/aws-smart-product-onboarding:environment:demo` |
| Branch-env deploy role (output `BranchEnvDeployRoleArn`) | Trusts only `...:environment:branch-env-auto` and `...:environment:branch-env-approval` |
| AWS Budgets monthly cost budget, USD 2,000 for the account | Email alerts at 80% and 100% actual and 100% forecasted spend |

Trust conditions on both roles:

```
StringEquals:
  token.actions.githubusercontent.com:aud: sts.amazonaws.com
  token.actions.githubusercontent.com:sub: [repo:aws-samples/aws-smart-product-onboarding:environment:<name>, ...]
```

Exact matches only, with no wildcards. A job with no `environment:`, or a
`pull_request` job, gets the `sub` value `...:pull_request` or `...:ref:...`,
and STS refuses it. The roles do not depend on the `job_workflow_ref` or
`repository_id` claims. Maximum session duration is 1 hour.

Permissions, the same for both roles but scoped to their own environment:

- `sts:AssumeRole` and `sts:TagSession` on the default CDK bootstrap roles
  (`cdk-hnb659fds-{deploy,file-publishing,image-publishing,lookup}-role-<account>-<region>`).
- SSM read and `PutParameter` on the environment's own parameters: demo
  `/ProductCategorization/*`, branch `/ProductCategorization/pr-*`.
- Read on `/smart-product-onboarding/shared-data/*` and on the shared-data
  bucket. The stack reads the bucket name from that SSM parameter at deploy
  time, so deploy the shared-data stack first.
- Cognito `AdminCreateUser`, `AdminDeleteUser`, `AdminGetUser` and
  `AdminSetUserPassword`, for e2e test users, only on user pools whose
  `aws:cloudformation:stack-name` tag is `smart-product-onboarding` (demo) or
  matches `pr-*-smart-product-onboarding` (branch).

Tags: `owner=aws-latam-pace`, `purpose=smart-product-onboarding-ci-identity`,
`pace:lifecycle=long-lived`, `pace:review-date=2027-06-30`.

## Accepted risk: default bootstrap, admin execution role

Both roles deploy through the default CDK bootstrap (qualifier `hnb659fds`). Its
CloudFormation execution role has `AdministratorAccess`. So a role that can run
`cdk deploy` can make CloudFormation create anything in the account, and the
branch-env role could change the demo stack, the shared-data stack or this
stack through CloudFormation.

The project owner chose this over a separate scoped bootstrap qualifier with a
permissions boundary. The controls that remain:

- The GitHub environments `demo`, `branch-env-auto` and `branch-env-approval`
  allow deployments only from `main`. A workflow edited on another branch cannot
  get an OIDC token for these roles.
- Branch deploys run a pre-synthesized assembly in a job that runs no PR code.
  Fork PRs need a maintainer's approval in `branch-env-approval`.
- The account holds only synthetic or public data and is used only for this
  sample.

Revisit this before the account holds anything else.

## Deploy (once per account, by a person)

Prerequisites: account admin credentials for the target account in `us-east-1`,
the default CDK bootstrap (`CDKToolkit`), and the shared-data stack deployed.

```bash
cd packages/infra
export AWS_PROFILE=<admin-profile>

pnpm exec cdk synth -a "npx ts-node -P tsconfig.json --prefer-ts-exts src/ci/main.ts" \
  -c budgetNotificationEmail=<team-email>

pnpm exec cdk deploy smart-product-onboarding-ci-identity \
  -a "npx ts-node -P tsconfig.json --prefer-ts-exts src/ci/main.ts" \
  -c budgetNotificationEmail=<team-email>
```

`budgetNotificationEmail` is optional. Without it, the budget has no alerts.
Pass the same value on every deploy, or the alerts are removed.

The stack always deploys to `us-east-1`.

## After deploying (repo admin)

1. Read the role ARNs from the stack outputs:

   ```bash
   aws cloudformation describe-stacks --stack-name smart-product-onboarding-ci-identity \
     --query 'Stacks[0].Outputs' --output table
   ```

2. In the GitHub repository settings, create the environments `demo`,
   `branch-env-auto` and `branch-env-approval`. Give each a deployment branch
   policy that allows only `main`. Add required reviewers on
   `branch-env-approval`.
3. Set repository variables `DEMO_ROLE_ARN` and `BRANCH_ENV_ROLE_ARN` to the
   outputs, and `AWS_REGION=us-east-1`.

## Check the trust policies

```bash
aws iam get-role --role-name <demo-role-name> --query 'Role.AssumeRolePolicyDocument'
aws iam get-role --role-name <branch-env-role-name> --query 'Role.AssumeRolePolicyDocument'
```

Each must show one `sts:AssumeRoleWithWebIdentity` statement with the
`StringEquals` conditions above, and no `*`.
