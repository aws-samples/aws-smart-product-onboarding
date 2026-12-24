# CI/CD roles and tags

The deploy workflows in `.github/workflows/` assume two AWS IAM roles through GitHub's OIDC provider. Nothing in this
repository creates those roles. The maintainers provision the OIDC provider and both roles in the target account
outside this repository. A fork that wants its own demo or branch environments must provision equivalent roles in its
own account. This page is the contract those roles must meet.

## GitHub environments and secrets

| Environment | Deployment branches | Reviewers | Secret | Used by |
| --- | --- | --- | --- | --- |
| `demo` | `main` only | optional | `DEMO_ROLE_ARN` | `demo-deploy.yml` |
| `branch-env-auto` | `main` only | none | `BRANCH_ENV_ROLE_ARN` | `branch-env.yml` (trusted authors), `branch-env-destroy.yml`, `branch-env-reaper.yml` |
| `branch-env-approval` | `main` only | required | `BRANCH_ENV_ROLE_ARN` | `branch-env.yml` (forks and other authors) |
| `deps-update` | `main` only | none | `DEPS_UPDATE_TOKEN` | `weekly-deps.yml` |

**Approving a run in `branch-env-approval` deploys that pull request's template with account-admin rights** (the
default CDK bootstrap execution role has `AdministratorAccess`), so review the PR's code and infrastructure changes
as you would an admin change before you approve.

`DEPS_UPDATE_TOKEN` is a fine-grained personal access token for this repository only, with Contents and Pull
requests read and write, owned by the team machine account `aws-latam-pace-blueprint-maintainer` (any user with
write permission works; a GitHub App token does not, because `gate.py` never trusts a bot). `weekly-deps.yml` pushes
its weekly lockfile refresh and opens the pull request with it, because GitHub starts no workflow for a push made
with `GITHUB_TOKEN`. That user authors the PR, so the branch environment deploys it without an approval, before
anyone has reviewed the new versions. The maintainers accept that, given the 7-day release-age cooldown, no package
code running where the token is reachable, and a sandbox account with synthetic data. Create the environment with
its branch restriction before you add the secret, and rotate the token before it expires: an expired token fails
the workflow and opens its issue.

Store the role ARNs as environment secrets, not variables. Actions logs print variables, and an ARN contains the
account ID. Optional repository variables: `AWS_REGION` (default `us-east-1`), `OWNER_TAG` and `PURPOSE_TAG` (stack
tags), `GPC_S3_KEY` (category tree key in the shared-data bucket), and `BRANCH_ENV_REAPER_ARMED` (`true` lets the
reaper delete; any other value keeps it plan-only).

## Required check: "Branch env: deploy + e2e"

`branch-env.yml` runs from `main`, so it posts its result to the PR as a check run named **Branch env: deploy +
e2e** on the PR's head SHA:

- `in_progress` while it deploys and tests;
- `success` or `failure` after the e2e tests, with the environment name and the e2e counts;
- `action_required` when the author is a fork or has no write permission, until a maintainer comments
  `/deploy-env <full head sha>` or uses **Run workflow**;
- `success` with "No deployable change: only docs changed" when every changed file is `*.md` or under
  `documentation/`.

A new push has a new head SHA without the check, so the PR is blocked again until that commit has run.

To make the check required, a repository admin adds a **separate** ruleset on `main` (this repository does not
create rulesets):

- target: the default branch;
- rule "Require status checks to pass": the check `Branch env: deploy + e2e` from the **GitHub Actions** app
  (integration ID 15368), so a check with the same name from another app does not count;
- bypass list: **empty**.

It must be a ruleset of its own, because a bypass applies to a whole ruleset. The admin bypass on the existing
"protect main" ruleset skips every rule in it, so a required check added there would be bypassed along with the
review rules. In a separate ruleset with no bypass actors, the e2e requirement holds even when an admin bypasses
"protect main".

No workflow triggered by `pull_request` may have `checks: write` or `statuses: write` (except the AI review lanes,
which post their own differently named checks). `.github/scripts/tests/test_pr_report.py` enforces this. For fork
PRs GitHub grants only a read-only token anyway.

## Trust policy

Each role has one `sts:AssumeRoleWithWebIdentity` statement for the provider `token.actions.githubusercontent.com`.
Every condition is `StringEquals`, with no wildcards:

| Claim | Demo role | Branch role |
| --- | --- | --- |
| `aud` | `sts.amazonaws.com` | `sts.amazonaws.com` |
| `sub` | `repo:<owner>/<name>:environment:demo` | `repo:<owner>/<name>:environment:branch-env-auto` and `...:environment:branch-env-approval` |
| `repository_id` | the repository's numeric ID (`gh api repos/<owner>/<name> -q .id`) | same |
| `job_workflow_ref` | `<owner>/<name>/.github/workflows/demo-deploy.yml@refs/heads/main` | `.../branch-env.yml@refs/heads/main`, `.../branch-env-destroy.yml@refs/heads/main`, `.../branch-env-reaper.yml@refs/heads/main` |

`sub` ties a role to a protected environment. `repository_id` stops a recreated repository that reuses the name.
`job_workflow_ref` names the workflow files on `main` that may use the role; no credentialed job calls a reusable
workflow, so the claim names these files themselves. IAM rejects a trust policy that conditions on `repository_id`
without `sub` or `job_workflow_ref`. Set the maximum session duration to 1 hour; the deploy refreshes its credentials
after `cdk deploy`.

## Permissions

Both roles, each scoped to its own environment (demo: the stack `smart-product-onboarding`; branch: stacks
`pr-*-smart-product-onboarding`):

- `sts:AssumeRole` and `sts:TagSession` on the CDK bootstrap roles (`cdk-<qualifier>-deploy-role-*`,
  `file-publishing`, `image-publishing`, `lookup`). The deploy itself runs through those roles.
- SSM `GetParameter`, `GetParameters`, `GetParametersByPath` and `PutParameter` on the environment's parameters
  (demo `/ProductCategorization/*` but not `/ProductCategorization/pr-*`; branch `/ProductCategorization/pr-*`), and
  `GetParameter` on `/smart-product-onboarding/shared-data/*`.
- `s3:GetObject` and `s3:ListBucket` on the shared-data bucket that holds the category trees.
- `cloudformation:DescribeStacks` and `cloudformation:ListStacks` on `*`: the reaper and the capacity check list
  stacks (a `describe-stacks` call without a stack name is authorized as `ListStacks` too), and configure reads the
  `SSMParameterPrefix` output.
- `dynamodb:DescribeTable` and `dynamodb:BatchGetItem` on the shared `SmartProductOnboarding-english_vectors` table.
- `s3:PutObject`, `GetObject`, `ListBucket` and `DeleteObject` on the environment's configuration bucket (CDK names it
  after the stack: `smart-product-onboarding-configurationbucket*` or `pr-*-smart-product-onbo*-configurationbucket*`;
  CloudFormation shortens the stack name inside branch bucket names, as in `pr-175-smart-product-onbo-configurationbucket...`).
- Cognito `AdminCreateUser`, `AdminDeleteUser`, `AdminGetUser` and `AdminSetUserPassword` on the environment's user
  pool, for the e2e test user.

The branch role can also tear environments down:

- `cloudformation:DeleteStack` on `pr-*-smart-product-onboarding` stacks, and `iam:PassRole` on the CDK execution role
  limited to `iam:PassedToService=cloudformation.amazonaws.com` (DeleteStack reuses the stack's role).
- `ssm:DeleteParameter` on `/ProductCategorization/pr-*` (the configure script creates `CategorizationConfig` outside
  the stack).
- `cloudformation:DescribeStackResources` on `pr-*-smart-product-onboarding` stacks, and `s3:ListBucket`,
  `s3:ListBucketVersions`, `s3:DeleteObject` and `s3:DeleteObjectVersion` on `pr-*-smart-product-onbo*`
  buckets. S3 delivers server access logs late, so a log can land in the logs bucket after the stack emptied it; the
  teardown then waits for delivery to settle, empties the stack's failed buckets and deletes the stack again.

Neither role needs IAM write permissions. The stack grants its functions read access to the shared table itself.

## Tag contract

| Tag | Value | Set by |
| --- | --- | --- |
| `cicd:repo` | `<owner>/<name>` (`github.repository`) | the deploy workflow |
| `cicd:env` | `demo` or `pr-<n>` | the stack and the deploy workflow |
| `cicd:pr` | `<n>`, branch environments only | the stack and the deploy workflow |

The reaper and the destroy workflow delete a stack only when its name is `pr-<n>-smart-product-onboarding`, its
`cicd:env` and `cicd:pr` match that `<n>`, and its `cicd:repo` is this repository. The capacity check counts every
`cicd:env=pr-*` stack in the account, from any repository, and refuses a new environment once 20 exist, because the
cap protects account-wide quotas. The optional `owner` and `purpose` tags come from repository variables.
