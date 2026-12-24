## What this repository is

An AWS sample: a TypeScript CDK app (`packages/infra`) that deploys an API Gateway REST API with a
Cognito authorizer, Python and TypeScript Lambda handlers, Step Functions workflows, S3 buckets,
DynamoDB tables and Amazon Bedrock calls, plus a React website (`packages/website`). The API is
defined in OpenAPI (`packages/api/model`) and its runtimes are generated from it. GitHub Actions
workflows and their helper scripts (`.github`) build, review and deploy pull requests.

## Rule classes

Every blocking finding names exactly one of these in its `Anchor:` line. Use the class whose
definition fits as written. A finding that fits a class only by stretching it (model output or
product text treated as a secret, a hardening idea treated as missing validation) belongs under
`defect` if it has an observable wrong outcome in normal use, and is not a finding otherwise.

- `auth-on-route`: an API route, Lambda URL, bucket or other endpoint reachable without the
  Cognito authorizer or IAM auth it needs; an authorizer removed or bypassed; one user able to read
  or change another user's data.
- `request-validation`: input from a request, an S3 object, a CSV row or a model response used
  without the validation it needs (types, sizes, allowed values, path or key prefixes), where the
  missing check causes a wrong result, a crash or access outside the caller's data.
- `iam-least-privilege`: a grant wider than the code needs, such as `*` actions or resources, a
  whole-bucket or whole-table grant where a prefix or a single resource would do, or a new trust
  relationship.
- `logical-id-stability`: a CDK change that renames or moves a construct so a stateful resource
  (table, bucket, user pool, log group) gets a new logical ID and is replaced, losing data.
- `secrets-log-hygiene`: credentials, tokens, keys or account-specific values committed to the
  repository, or request headers, tokens, user identities or personal data written to logs or
  responses.
- `broken-contract`: a change to the OpenAPI model, a handler, a Step Functions state, an
  environment variable or a config file that a caller, the website, a test or a deploy step still
  relies on in the old form.
- `weakened-tests-ci`: a test, assertion, cdk-nag rule or CI check removed, skipped, loosened or
  made unable to fail, without the behaviour it covered being removed too.
- `defect`: any other bug with an observable wrong outcome in normal use.

## What normal use means

Normal use is someone doing what the repository's own README files, notebooks, workflows and
tests describe, with the data and configuration it ships or documents: deploying the stacks,
deploying again over an existing deployment, running the notebooks a second time, using the
website, calling the API with any value the OpenAPI model allows, choosing any model or setting the
configuration offers, and opening, updating and closing a pull request through the workflows.

Where the changed code is itself a security check or a trust boundary (an authorizer, request
validation, a check on content a pull request supplies, an IAM trust policy), input written to get
past it is normal use, because stopping that input is what the code is for.

## What is not a finding

Authors act on every blocking item, so an item that does not hold up costs them a round of work.
On this repository's earlier pull requests the items that did not hold up were mostly of the kinds
below. Leave these out unless the change itself creates the situation:

- Style, naming, formatting, missing comments, refactoring ideas, performance without a measured
  problem, a new test that could assert more.
- Something that only goes wrong if a caller misuses an API in a way the code does not do.
- Two things happening at once that the repository runs one at a time: the same user in two browser
  tabs, two operators running the same notebook or script, a deployment while requests are in
  flight, workflow runs that a concurrency group already serializes.
- Sizes and inputs the shipped data and documented setup never produce: a hand-edited data file,
  thousands of changed files, object counts or argument lengths far beyond what the code handles
  today, a GitHub or AWS setup the repository does not use.
- A transient failure of an AWS or GitHub call, a cancelled job or a timeout, when the code then
  stops with an error or leaves things for the next run to clean up. Failing safe is not a defect.
- Hardening against hostile input in code that is not a security check or trust boundary.
- Behaviour the base already had, in code the change neither edits nor makes newly reachable.
- A choice the files document on purpose, restated as a problem.
- A statement about what a tool, an API or a test run does that the files shown cannot confirm,
  such as "this test will fail" without the assertion and the value that fails it, or "this flag
  does not exist".
- Documentation that could be more precise. Documentation that tells the reader to do something
  the code shown contradicts is a finding.

For calibration, these kinds of item did hold up on earlier pull requests, and authors fixed them:
a notebook step that fails the sixth time it is run because each run adds an IAM policy version; a
validator that rejects the fallback answer its own prompt asks the model to give; a supported model
choice that the new code path cannot call; a test nested so that it can never fail; an error
message that prints the caller's role ARN into a public CI log; a branch teardown that leaves a
resource behind when the README says nothing is left.
