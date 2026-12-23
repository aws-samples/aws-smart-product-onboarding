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
| Shared-data S3 bucket (output `SharedDataBucketName`, SSM `/smart-product-onboarding/shared-data/bucket-name`) | Category trees (such as the GS1 GPC JSON) used by the demo and every branch environment, under `category-trees/<tree>/`. Private, S3-encrypted, versioned, TLS only, retained when the stack is deleted. Current objects never expire; old versions expire after 90 days |
| AWS Budgets monthly cost budget, USD 2,000 for the account | Email alerts when actual spend exceeds 80% and 100%, and when forecasted spend exceeds 100% |

Trust conditions on both roles:

```
StringEquals:
  token.actions.githubusercontent.com:aud: sts.amazonaws.com
  token.actions.githubusercontent.com:sub: [repo:aws-samples/aws-smart-product-onboarding:environment:<name>, ...]
  token.actions.githubusercontent.com:repository_id: <githubRepositoryId>
  token.actions.githubusercontent.com:job_workflow_ref: [aws-samples/aws-smart-product-onboarding/.github/workflows/<file>@refs/heads/main, ...]
```

- `sub`: exact match, no wildcards. A job with no `environment:`, or a
  `pull_request` job, gets the `sub` value `...:pull_request` or
  `...:ref:...`, and STS refuses it.
- `repository_id`: stops a recreated repository that reuses the name.
- `job_workflow_ref`: only these workflow files on `main` qualify. Demo role:
  `demo-deploy.yml`. Branch-env role: `branch-env.yml`,
  `branch-env-destroy.yml` and `branch-env-reaper.yml`. No credentialed job
  calls a reusable workflow, so the claim names these files themselves.

IAM enforces both extra claims. Maximum session duration is 1 hour.

Permissions, the same for both roles but scoped to their own environment:

- `sts:AssumeRole` and `sts:TagSession` on the default CDK bootstrap roles
  (`cdk-hnb659fds-{deploy,file-publishing,image-publishing,lookup}-role-<account>-<region>`).
- SSM read and `PutParameter` on the environment's own parameters: demo
  `/ProductCategorization/*`, branch `/ProductCategorization/pr-*`.
- Read on `/smart-product-onboarding/shared-data/*`, and `s3:GetObject` and
  `s3:ListBucket` on the shared-data bucket.
- Cognito `AdminCreateUser`, `AdminDeleteUser`, `AdminGetUser` and
  `AdminSetUserPassword`, for e2e test users, only on user pools whose
  `aws:cloudformation:stack-name` tag is `smart-product-onboarding` (demo) or
  matches `pr-*-smart-product-onboarding` (branch).
- `cloudformation:DescribeStacks` on `*` (the reaper and the capacity check
  list stacks; configure reads the `SSMParameterPrefix` output).
- `dynamodb:DescribeTable` and `dynamodb:BatchGetItem` on the shared
  `SmartProductOnboarding-english_vectors` table, for configure.
- `s3:PutObject`, `GetObject`, `ListBucket` and `DeleteObject` on the
  environment's own configuration bucket: demo
  `smart-product-onboarding-configurationbucket*`, branch
  `pr-*-smart-product-onboarding-configurationbucket*`.

The branch-env role can also tear branch environments down (the reaper and the
destroy-on-close workflow): `cloudformation:DeleteStack` on
`pr-*-smart-product-onboarding` stacks, `iam:PassRole` on the CDK `cfn-exec`
role only to CloudFormation (DeleteStack reuses the stack's role), and
`ssm:DeleteParameter` on `/ProductCategorization/pr-*`. Neither role has IAM
write permissions.

Tags: `owner=<owner>` and `purpose=smart-product-onboarding-ci-identity`.
Account lifecycle tags (`pace:*`) belong to the account record, not to
resources in the account.

## Deploy-time values (CDK context)

Values that matter only to the account owners are not in the code. Pass them on
every synth and deploy. The CI workflows will read them from repository
variables.

| Context key | Required | Used for |
|---|---|---|
| `owner` | yes | `owner` tag: the people who own the account (aliases) |
| `githubRepositoryId` | yes | `repository_id` trust condition. Get it with `gh api repos/aws-samples/aws-smart-product-onboarding -q .id` |
| `budgetNotificationEmail` | no | Budget alert recipient. Without it the budget has no alerts |
| `githubOidcProviderArn` | no | ARN of an existing GitHub OIDC provider to use instead of creating one. Leave it unset for the default, one account per blueprint. Set it only when several blueprints share an account and another stack already owns the provider |

The account comes from your credentials (`CDK_DEFAULT_ACCOUNT`). The region is
always `us-east-1`.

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

Prerequisites: account admin credentials for the target account and the
default CDK bootstrap (`CDKToolkit`) in `us-east-1`. Unless you pass
`githubOidcProviderArn`, the account must have no other IAM OIDC provider for
`token.actions.githubusercontent.com` (IAM allows one per URL). No other stack
may own the SSM parameter
`/smart-product-onboarding/shared-data/bucket-name`.

```bash
cd packages/infra
export AWS_PROFILE=<admin-profile>
CI_APP='npx ts-node -P tsconfig.json --prefer-ts-exts src/ci/main.ts'
CTX=(-c owner=<aliases> -c githubRepositoryId=<id>
     -c budgetNotificationEmail=<email>)

pnpm exec cdk synth -a "$CI_APP" "${CTX[@]}"
pnpm exec cdk deploy smart-product-onboarding-ci-identity -a "$CI_APP" "${CTX[@]}"
```

Pass the same values on every deploy. Adding, changing or omitting
`budgetNotificationEmail` replaces the budget. CloudFormation creates the new
budget and then deletes the old one, so the alert settings follow the latest
deploy.

## Upload a category tree

Do not commit category trees to the repository. GS1 GPC files are large and
licensed by GS1.

```bash
BUCKET=$(aws ssm get-parameter --region us-east-1 --name /smart-product-onboarding/shared-data/bucket-name \
  --query Parameter.Value --output text)
aws s3 cp GPC_as_of_May_2026_v20260520_GB.json \
  "s3://$BUCKET/category-trees/gpc/GPC_as_of_May_2026_v20260520_GB.json"
```

## After deploying (repo admin)

1. Read the role ARNs from the stack outputs:

   ```bash
   aws cloudformation describe-stacks --region us-east-1 --stack-name smart-product-onboarding-ci-identity \
     --query 'Stacks[0].Outputs' --output table
   ```

2. In the GitHub repository settings, create the environments `demo`,
   `branch-env-auto` and `branch-env-approval`. Give each a deployment branch
   policy that allows only `main`. Add required reviewers on
   `branch-env-approval`.
3. Store the role ARNs as environment secrets, not variables. Actions logs
   print variables, and the ARNs contain the account ID. Set `DEMO_ROLE_ARN`
   in the `demo` environment, and `BRANCH_ENV_ROLE_ARN` in both
   `branch-env-auto` and `branch-env-approval`. `AWS_REGION=us-east-1` can be a
   repository variable.

## Check the trust policies

```bash
aws iam get-role --role-name <demo-role-name> --query 'Role.AssumeRolePolicyDocument'
aws iam get-role --role-name <branch-env-role-name> --query 'Role.AssumeRolePolicyDocument'
```

Each must show one `sts:AssumeRoleWithWebIdentity` statement with the conditions
above, with no `*` in any trust condition.
