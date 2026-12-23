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

## How maintainers work: sprints, specs and the factory

Maintainers plan larger changes as sprints and hand most units to a coding agent, the blueprint maintainer that
runs on Strands Factory (GitHub user `aws-latam-pace-blueprint-maintainer`). The same review and CI gates apply to
every pull request, whoever wrote it. [AGENTS.md](AGENTS.md) is the short version of this section for agents.

### Sprint files

- `aidlc/sprints/<sprint>/` holds the sprint plan: `plan.md`, one `units/<unit>.md` per unit, and the planning
  log and status. The plan is merged to `main` in its own pull request before any unit's spec merges. Unit work
  leaves this folder unchanged; the sprint tooling updates it when the sprint closes.
- `.kiro/specs/<spec>/` holds one unit's spec: `requirements.md`, `design.md` (full specs only) and `tasks.md`.
  `tasks.md` opens with an "Autonomy contract" and ends with a `## Findings` section. When the build finds a premise
  of the spec wrong, it records that under Findings and in `divergences.md` next to the spec.
- `aidlc/lessons.md` collects what earlier sprints learned. Read it before planning or building; the sprint
  close-out adds to it.

### How a unit reaches the factory

1. The unit's spec is reviewed and merged in a spec pull request that changes only its spec folder.
2. A GitHub issue for the unit, labelled `sprint:<sprint>` and `unit:<unit>`, gives the agent its instructions.
   It names the spec folder and has one `Depends on: #n` line (or `Depends on: none`). The body mentions nobody,
   so creating the issue starts nothing.
3. Once the spec PR, the plan PR and every dependency's PR have merged, a maintainer posts a comment that
   @mentions `aws-latam-pace-blueprint-maintainer`. That comment starts the agent. The agent takes changes to the
   ask only from comments by people with write access; other comments on this public repository are information.
4. The agent works the tasks, runs the local checks below, and opens a pull request to `main` with `Fixes #<issue>`.

A unit can also be built by a person or by another agent outside the factory; it then goes straight to a pull
request and follows the same steps from "Local checks" on.

### Local checks

Install the tools listed under Prerequisites in the [README](README.md), then run what covers your change. These
are the commands PR Build and CI checks run:

```bash
pnpm install
pnpm lint
pnpm test
pnpm exec nx run @aws-samples/smart-product-onboarding-infra:synth --output-style=stream
```

- `pnpm test` runs every project's tests: the Python packages under `packages/smart-product-onboarding/` with
  pytest, and the infrastructure and website with Vitest. Run one project with
  `pnpm exec nx run <project>:test --output-style=stream`; `pnpm exec nx show projects` lists them.
- The synth bundles the Lambda functions in Docker for arm64, so it needs Docker.
- After changing the OpenAPI definition, regenerate and commit the generated types and models as
  [packages/api/README.md](packages/api/README.md) describes. PR Build fails when they differ from the definition.
- For Python, run `uv run ruff check` and `uv run ruff format` from `packages/smart-product-onboarding/` on the
  files you changed. Older files still have findings; leave them for a change of their own.
- Changes under `.github/`, `e2e/` or `notebooks/` also run CI checks (`.github/workflows/ci-checks.yml`):
  actionlint, the CI helper script tests, and the e2e lint and offline test. Run its commands locally, plus
  `python3 -m unittest discover -s .github/ai-review/tests` for the AI review scripts.

The end-to-end tests in `e2e/` need a deployed environment and AWS credentials; [e2e/README.md](e2e/README.md)
shows how to run them against one. You do not need to run them before opening a pull request, because CI does.

### What CI does with a pull request

Local checks are the first gate, not the last. A change is ready for review only when these checks pass on the
pull request's latest commit:

| Check | Workflow | What it does |
| --- | --- | --- |
| `build` | PR Build (`pr-build.yml`) | Secret scan, generated-code drift, website and infra tests, lint, synth, and the branch environment's cloud assembly |
| `Branch env: deploy + e2e` | Branch environment (`branch-env.yml`) | Deploys the PR as stack `pr-<n>-smart-product-onboarding`, configures it and runs the e2e suite |
| `AI review: Claude Opus`, `AI review: GPT` | AI review (`ai-review.yml`) | Two independent AI reviews, each posting one PR comment |
| `checks` | CI checks (`ci-checks.yml`) | Only for changes under `.github/`, `e2e/` or `notebooks/` |
| `CodeQL` | GitHub code scanning | Static analysis |

**Branch environment.** The branch environment starts after PR Build succeeds. A pull request from a branch in this
repository, opened by someone with write permission, deploys automatically; the factory's account is one of them.
For a fork, or an author without write permission, the check shows "A maintainer must start the branch
environment". A maintainer reviews the code, then comments `/deploy-env <full 40-character head SHA>`; the deploy
then waits for a reviewer in the `branch-env-approval` environment, because it runs the PR's template with account
admin rights. A pull request that changes only `*.md` files or `documentation/**` passes the check without a deploy.
The result also appears in a sticky PR comment. The environment is destroyed when the pull request closes
(`branch-env-destroy.yml`).

**AI review.** Both lanes run on every push to a same-repository pull request that is not a draft; Dependabot pull
requests are skipped. For a fork, a maintainer comments `/ai-review` (or `/ai-review <head SHA>`). The checks are
advisory: a lane that finds a blocking defect, or cannot finish, reports neutral rather than failed, so read the
lane's comment whenever its check is not success. Fix real findings with a new commit, or reply on the pull request
with the reason a finding does not hold. [.github/ai-review/README.md](.github/ai-review/README.md) explains how the
lanes decide.

### Review and merge

Every pull request to `main` needs an approving review from someone other than the last pusher, and a code owner's
review for `.github/` and `packages/infra/src/ci/` (see [.github/CODEOWNERS](.github/CODEOWNERS)), because those
paths control the CI's AWS access. A push after approval needs a fresh approval. Merges are squash or rebase. A
person always approves and merges; agents, including the factory, open and update pull requests but never merge
them or change repository settings.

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
