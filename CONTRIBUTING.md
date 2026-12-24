# Contributing Guidelines

Thank you for your interest in contributing to our project. Whether it's a bug report, new feature, correction, or
additional
documentation, we greatly value feedback and contributions from our community.

Please read through this document before submitting any issues or pull requests to ensure we have all the necessary
information to effectively respond to your bug report or contribution.

## Reporting Bugs/Feature Requests

We welcome you to use the GitHub issue tracker to report bugs or suggest features.

When filing an issue, please check existing open, or recently closed, issues to make sure somebody else hasn't already
reported the issue. Please try to include as much information as you can. Details like these are incredibly useful:

* A reproducible test case or series of steps
* The version of our code being used
* Any modifications you've made relevant to the bug
* Anything unusual about your environment or deployment

## Contributing via Pull Requests

Contributions via pull requests are much appreciated. Before sending us a pull request, please ensure that:

1. You are working against the latest source on the *main* branch.
2. You check existing open, and recently merged, pull requests to make sure someone else hasn't addressed the problem
   already.
3. You open an issue to discuss any significant work - we would hate for your time to be wasted.

To send us a pull request, please:

1. Fork the repository.
2. Modify the source; please focus on the specific change you are contributing. If you also reformat all the code, it
   will be hard for us to focus on your change.
3. Ensure local tests pass.
4. Commit to your fork using clear commit messages.
5. Send us a pull request, answering any default questions in the pull request interface.
6. Pay attention to any automated CI failures reported in the pull request, and stay involved in the conversation.

GitHub provides additional document on [forking a repository](https://help.github.com/articles/fork-a-repo/) and
[creating a pull request](https://help.github.com/articles/creating-a-pull-request/).

## Development flow

This applies to every contributor, person or coding agent.

### Sprints and specs

Larger changes are planned as sprints. `aidlc/sprints/<sprint>/` holds the plan (`plan.md` and one
`units/<unit>.md` per unit), merged to `main` before work starts. Each unit gets a spec in `.kiro/specs/<spec>/`
(`requirements.md`, `design.md` for a full spec, `tasks.md`), reviewed and merged in its own pull request before
the unit is built. A unit may also come with a GitHub issue labelled `sprint:<sprint>` and `unit:<unit>`, whose
`Depends on:` line names the issues that must be done first. Leave `aidlc/sprints/` unchanged in unit work, and
record premises that prove wrong under `## Findings` in `tasks.md` and in `divergences.md` next to the spec.
[aidlc/lessons.md](aidlc/lessons.md) collects what earlier sprints learned; read it first.

### Branch names

Name a branch by the kind of change it holds:

- `feat/`: a new feature.
- `fix/`: a bug fix.
- `chore/`: dependency, tooling and CI upkeep.
- `dev/`: any other code change that needs a deployment to test.
- `docs/`: documentation only.

A pull request that changes only Markdown or `documentation/` skips the branch environment, whatever its branch
name.

### Checks before you push

Install the tools under Prerequisites in the [README](README.md), then run what covers your change:

```bash
pnpm install
pnpm lint
pnpm test
pnpm exec nx run @aws-samples/smart-product-onboarding-infra:synth --output-style=stream
```

- The synth bundles the Lambda functions in Docker.
- After changing the OpenAPI definition, regenerate and commit the generated code as
  [packages/api/README.md](packages/api/README.md) describes.
- Changes under `.github/`, `e2e/` or `notebooks/` also run [CI checks](.github/workflows/ci-checks.yml); its steps
  are the commands to run locally.
- With AWS credentials for a sandbox account you can deploy your own stack (see Build and Deploy in the README)
  and run the end-to-end tests against it ([e2e/README.md](e2e/README.md)). This is optional: the pull request
  runs them for you.

### Security checks (SAST)

Run these before you open a pull request and again before every push to it. A secret that reaches a pushed
commit stays in the history, and fixing a finding before review is cheaper than after.

| Check | What it finds | Run locally |
| --- | --- | --- |
| gitleaks, with the rules in `.gitleaks.toml` | Secrets and AWS account IDs in commits and commit messages | Automatic on `git commit` through the [lefthook](lefthook.yml) hooks that `pnpm install` sets up (`pnpm exec lefthook install` if they are missing; needs `gitleaks` 8.19 or later on your path; PR Build uses 8.30.1). Before pushing, scan the whole branch as PR Build does (commands below). |
| cdk-nag (`AwsSolutionsChecks`) | Insecure infrastructure settings in the CDK stack | `pnpm exec nx run @aws-samples/smart-product-onboarding-infra:test --output-style=stream` fails on any unsuppressed `AwsSolutions` error; the synth reports them too. |

Set `BASE` to this repository's `main`, fetched first, so the range holds only your commits:

```bash
# In a clone of this repository:
git fetch origin +main:refs/remotes/origin/main && BASE=origin/main
# In a clone of a fork, add this repository as upstream once, then:
#   git remote add upstream https://github.com/aws-samples/aws-smart-product-onboarding.git
#   git fetch upstream +main:refs/remotes/upstream/main && BASE=upstream/main
gitleaks git --log-opts="-m $BASE..HEAD" --config .gitleaks.toml --redact --no-banner
git log --format=%B "$BASE..HEAD" | gitleaks stdin --config .gitleaks.toml --redact --no-banner
```

Optionally, [Automated Security Helper (ASH)](https://github.com/awslabs/automated-security-helper) runs many
scanners in one command (Bandit, Semgrep and Opengrep, detect-secrets, Checkov, Grype, Trivy, actionlint, zizmor
and others). It needs Python 3.10 to 3.14 and uv; `ash dependencies install` adds most scanner binaries, and
cfn-nag needs Ruby (`gem install cfn-nag`). Write its output outside the repository:

```bash
uv tool install git+https://github.com/awslabs/automated-security-helper.git@v3.8.0   # or pipx install with the same URL
ash dependencies install
ash --mode local --output-dir /tmp/ash-output     # or --mode precommit for the Python-based scanners only
```

ASH does not replace the two checks above: it runs gitleaks without `.gitleaks.toml`, and its cdk-nag scans
CloudFormation templates checked into the tree, not the CDK app. Expect findings the repository has not triaged
yet; a scan is useful for spotting new ones in the files you changed.

These run only on GitHub:

- GitHub secret scanning with push protection. It refuses a push that contains a known secret format, and the
  refusal appears in the `git push` output, not on the pull request.

These report on the pull request:

- CodeQL code scanning (GitHub default setup) for Actions workflows, JavaScript/TypeScript and Python.
- `.github/scripts/check-assembly.py`, which checks the synthesized branch-environment assembly before it is
  deployed with AWS credentials.
- The two AI review lanes, whose rubric includes auth, request validation and IAM least privilege.

### What decides done

Local checks are the first gate. A change is done when `build` and `Branch env: deploy + e2e` pass on the pull
request's latest commit, and every AI review finding on that commit is fixed or answered:

- `build` ([PR Build](.github/workflows/pr-build.yml)): secret scan, generated-code drift, tests, lint and synth.
- `Branch env: deploy + e2e` ([Branch environment](.github/workflows/branch-env.yml)): deploys the PR as its own
  stack, `pr-<n>-smart-product-onboarding`, and runs the e2e suite. It starts after `build` succeeds. A
  same-repository PR from someone with write permission deploys automatically; for other PRs a maintainer reviews
  the code and comments `/deploy-env <full head SHA>`. A PR that changes only Markdown or `documentation/` passes
  without a deploy. The environment is destroyed when the PR closes.
- `AI review: Claude Opus` and `AI review: GPT` ([AI review](.github/ai-review/README.md)): two independent
  reviews, each posting a PR comment. They skip drafts, and a maintainer starts them on fork PRs with
  `/ai-review`. They are advisory: a lane that finds a blocking defect or cannot finish reports neutral, so read
  its comment unless the check is success. Fix real findings with a new commit, or reply with the reason a finding
  does not hold; a neutral check with an answered finding does not hold the PR back.

### Weekly dependency update

Every Monday, [Weekly dependency update](.github/workflows/weekly-deps.yml) refreshes `pnpm-lock.yaml` and each
`uv.lock` within the ranges in the manifests, taking only releases at least 7 days old, and opens a
`chore/weekly-deps-<date>` PR, which deploys and runs e2e like any other PR. If the update, the build or the e2e
fails, it opens an issue that mentions @aws-latam-pace-blueprint-maintainer. Version ranges are left alone, so major
upgrades still need a person.

### Review and merge

A person approves and merges every pull request. The approval must come from someone other than the last pusher,
and changes to `.github/` or `packages/infra/src/ci/` also need a code owner (see
[.github/CODEOWNERS](.github/CODEOWNERS)) because they control the CI's AWS access. Agents open and update pull
requests but do not merge them or change repository settings.

## Finding contributions to work on

Looking at the existing issues is a great way to find something to contribute on. As our projects, by default, use the
default GitHub issue labels (enhancement/bug/duplicate/help wanted/invalid/question/wontfix), looking at any 'help
wanted' issues is a great place to start.

## Code of Conduct

This project has adopted the [Amazon Open Source Code of Conduct](https://aws.github.io/code-of-conduct).
For more information see the [Code of Conduct FAQ](https://aws.github.io/code-of-conduct-faq) or contact
opensource-codeofconduct@amazon.com with any additional questions or comments.

## Security issue notifications

If you discover a potential security issue in this project we ask that you notify AWS/Amazon Security via
our [vulnerability reporting page](http://aws.amazon.com/security/vulnerability-reporting/). Please do **not** create a
public github issue.

## Licensing

See the [LICENSE](LICENSE) file for our project's licensing. We will ask you to confirm the licensing of your
contribution.
