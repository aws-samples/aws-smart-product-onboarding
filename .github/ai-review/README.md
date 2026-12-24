# AI pull request review

Two advisory review lanes run on Amazon Bedrock: Claude Opus (`global.anthropic.claude-opus-5-6`) and
GPT (`global.openai.gpt-6.2-sol`). Each lane works alone and never sees the other lane's output. It
makes two model calls:

1. **Discovery** goes through every changed file and lists each candidate defect, without
   filtering for confidence.
2. **Falsification** tests each candidate and keeps only those it can derive from the code: a
   concrete trigger in normal use, the call path, and an observable wrong outcome. It lists the
   candidates it dropped, with the reason, under `Dropped:` in the comment.

The verdict is `PASS` or `BLOCK`. A blocking item must have a `Trigger:`, an `Outcome:` and an
`Anchor:` naming one of the rule classes in [`prompts/rubric.md`](prompts/rubric.md). A `BLOCK`
without such an item is published as `PASS`. A reply without the `[AI-REVIEWED] <head SHA>` marker
is published as incomplete, never as a pass.

Each lane posts one PR comment, which it replaces on the next run, and an `AI review: <lane>` check
run on the head commit. The checks are advisory: a `BLOCK` shows as a neutral check, and none of
them should be made required.

## What a lane remembers

A lane that has reviewed the pull request before is also shown:

- its own last review comment on the pull request, with the commit it reviewed. A lane never reads
  the other lane's comment;
- the diff from that commit to the head, so it can tell whether the code behind an earlier item
  has changed. After a rebase or force push there is no such diff, and every earlier item is tested
  again;
- the comments, line comments and reviews written by people with write or admin permission on the
  repository. Comments by anyone without that permission, such as an outside contributor who opened
  the pull request from a fork, and by bots are left out, so only someone who could change the code
  can answer a finding. A comment that is only the `/ai-review` command is left out too.

A lane with no earlier review gets none of this, so its first review is not affected by the
discussion. That includes a lane whose last run gave no verdict or had its block rejected, since
that run replaced its comment, and a lane whose earlier review was against a different base: after
the pull request is retargeted, or the base branch is rewritten, the lane starts again. A base
branch that only gained commits keeps the memory.

Discovery uses the earlier rounds only to find candidates
([`prompts/memory-discovery.md`](prompts/memory-discovery.md)); falsification decides them. There
the lane uses the earlier rounds to stop repeating itself ([`prompts/memory.md`](prompts/memory.md)). The rules
below apply to an item whose code has not changed; changed code is tested as it is now. An item a
maintainer answered is checked against the code and, if the code supports the answer, listed under
`Dropped` as answered. An item a maintainer accepted as a known limitation is listed as accepted.
An unanswered item that still holds is reported again under its earlier title. A comment cannot
tell the lane to pass a change: both blocks reach the model as untrusted data, like the diff.

A maintainer's reply to one lane's finding is visible to both lanes, so a lane can learn of the
other lane's finding from the reply.

## When it runs

- **Same-repo pull requests:** on every push (`ai-review.yml`). Draft and Dependabot pull
  requests are skipped.
- **Fork pull requests:** never automatically. A maintainer with write or admin permission
  comments `/ai-review` (or `/ai-review <head SHA>` to require that exact commit) on the pull
  request. `ai-review-command.yml` checks the commenter's permission, pins the head SHA and starts
  `ai-review-dispatch.yml` on the default branch, which reviews exactly that commit. The comment
  job itself holds no AWS access and runs no review.

## How it is kept safe

- Pull request code is read through the GitHub API as data. It is never checked out, built or run.
- The reviewer scripts and prompts come from the base commit, or from the default branch for
  `/ai-review`. The one exception is a same-repo pull request whose base has no reviewer yet,
  such as the one that adds it. Its workflow file comes from the pull request anyway.
- The pull request's title, description, diff and files, the lane's earlier review and the
  maintainers' comments reach the model wrapped in delimiters with a random nonce, labelled as
  untrusted data. The model has no tools.
- Workflows start with no token permissions and grant each job only what it needs. Checkouts use
  `persist-credentials: false`, and actions are pinned to commits.
- Python dependencies are installed with `--require-hashes` before any AWS credentials exist. The
  role is assumed only for the review step.
- Comments and check output are redacted for account IDs, ARNs, key and token shapes (including JWTs,
  GitHub tokens, private keys and `Authorization` values) before they are cut to length, and
  `@mentions` are neutralized.

## Setup

1. Deploy [`iam.yaml`](iam.yaml) as a CloudFormation stack in `us-west-2`, with `CAPABILITY_IAM`. If
   the account already has the GitHub OIDC provider, set `CreateOidcProvider=false`. The role trusts
   only `repo:<owner>/<repo>:environment:ai-review` with audience `sts.amazonaws.com`. It can only
   call `bedrock:InvokeModel` (which authorizes Converse) on the two global inference profiles, and
   on their models through those profiles.
2. Create a repository environment named `ai-review`.
3. Store the stack's `RoleArn` output as the secret `AI_REVIEW_ROLE_ARN` on the `ai-review`
   environment (`gh secret set AI_REVIEW_ROLE_ARN --env ai-review`). A secret is masked in the run
   logs, which are public on a public repository; a variable is printed. Until it is set, the lanes
   post a neutral "not configured" check and stop.

## Tests

```shell
python3 -m unittest discover -s .github/ai-review/tests
```
