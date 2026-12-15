# Review notes: Dependency toolchain refresh

## Verdict

**Request changes.** The requirements now trace every named unit story, NFR, and source risk. The remaining problems are contradictions between the design and tasks, checks that do not exercise the behavior they claim to prove, and two deployment risks that are not modeled.

## Reviewed files

- `/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/aidlc/sprints/dependabot-20261215/units/01-dependency-toolchain-refresh.md`
- `/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/requirements.md`
- `/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/design.md`
- `/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/tasks.md`

## Findings

### 1. High: step 1 is specified as one commit but the tasks create two

The unit requires one commit per bolt (`/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/aidlc/sprints/dependabot-20261215/units/01-dependency-toolchain-refresh.md:112-113`). Requirement 11.1 treats “gitleaks and pnpm 12” as one commit, and the design says steps 1-4 produce one commit each (`/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/requirements.md:247-248`; `/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/design.md:8-12`).

Tasks 1.6 and 1.13 instead create a gitleaks commit followed by a pnpm commit, and task 1.14 explicitly gates both (`/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/tasks.md:49-55,82-93`). Saying that two commits “count as one step” does not satisfy the one-commit requirement.

Required correction: either combine the staged gitleaks and pnpm changes into the bolt-1 commit, or change the unit, requirement 11.1, design overview, and later commit-count expectations consistently.

### 2. High: the fresh-clone hook proof runs before the final pnpm installation path exists

Task 1.7 clones the first, gitleaks-only commit and runs an unqualified `pnpm install` before task 1.8 adds `packageManager` and before task 1.10 adds `allowBuilds` (`/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/tasks.md:56-75`). At that point the repository does not select pnpm 12 or allow lefthook's build script. The spec's own measurement says the active pnpm is 11.23.0 and ignores the existing `package.json` pnpm settings.

This proof may fail for build-approval reasons or prove behavior under pnpm 11 rather than the required pnpm 12 installation path. Task 1.6 deliberately uses pnpm 9 for the first commit, making the mismatch explicit.

Required correction: run the requirement 1.8 fresh-clone proof after the pnpm-12 commit and invoke the version selected by `packageManager`. Keep the first-commit hook check separate if the first commit remains separate.

### 3. High: the gitleaks positive control omits two account-key forms required by the unit

The unit and requirement 1.1 require matches for ARN account fields and values after `account`, `account_id`, and `aws_account` keys (`/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/aidlc/sprints/dependabot-20261215/units/01-dependency-toolchain-refresh.md:76-80`; `/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/requirements.md:50-51`).

Requirement 1.3 and task 1.2 test only ARN, `account`, and the additional `aws_account_id` form. They never test the source-required `account_id` or `aws_account` forms (`/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/requirements.md:61-63`; `/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/tasks.md:29-33`). A regex regression in either required branch can therefore pass the positive control.

Required correction: test ARN, `account`, `account_id`, and `aws_account` independently. Keep `aws_account_id` as an additional case if desired.

### 4. High: lint and per-commit gates can pass after silently modifying tracked files

The design keeps `--fix` in the infra test and lint commands and adds it to the root lint target (`/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/design.md:147-151,245-255`). Task 3.5 preserves that behavior (`/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/tasks.md:146-148`). Neither the shared per-commit gate nor CI checks `git diff --exit-code` after `pnpm test` and `pnpm lint`.

A fixable lint violation can therefore be rewritten and return exit 0. The clean-checkout gate then reports the commit green even though the committed content did not pass unchanged; CI can do the same. Task 3.10 does not catch this because it switches to a different no-fix command instead of testing the actual `pnpm lint` path (`/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/tasks.md:167-176`).

This contradicts the unit's requirement that a red lint fails the PR and that each bolt passes before the next (`/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/aidlc/sprints/dependabot-20261215/units/01-dependency-toolchain-refresh.md:56-57,112-113`).

Required correction: make the normal lint targets non-mutating, reserving `--fix` for explicit fix targets, or fail every local and CI gate when lint/test leaves a tracked diff. The positive control must invoke the actual `pnpm lint` command and prove it fails without leaving a hidden fix.

### 5. High: the glob-override compatibility check never installs the override

Requirement 6.4 requires testing the tree under the glob override. The design and task 4.4 add the override and immediately run lint and tests, without running `pnpm install` or otherwise changing the resolved tree (`/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/design.md:276-280`; `/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/tasks.md:193-197`).

Those commands exercise the previously installed glob version. A green result cannot support keeping the override, and a failure cannot be attributed to it.

Required correction: install after adding the override, verify with `pnpm why glob` that the intended version is active, then run the checks. Restore and reinstall the prior resolution before evaluating the fallback path.

### 6. High: the branch may be deployed over a newer main commit it does not contain

Task 5.3 rebases only when main moved in a `package.json` or `pnpm-lock.yaml` (`/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/tasks.md:216-219`). The end-to-end flow then deploys current `origin/main` and updates that stack from the branch.

If main gained an infrastructure or website change without a dependency-file change, the branch need not contain it. The branch deployment can roll that change back in the standing sandbox, and the test no longer represents the upgrade path that will merge. This deployment risk is absent from the requirements and error handling.

Required correction: before synth comparison and again immediately before deployment, require the branch to contain the exact main commit used for the baseline. Rebase on any main movement, not only dependency changes, then repeat affected checkpoints.

### 7. Medium: template normalization is broader than the unit permits

The unit calls for normalizing asset hashes (`/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/aidlc/sprints/dependabot-20261215/units/01-dependency-toolchain-refresh.md:58-60`). The design and task 5.4 replace every 64-character hexadecimal string in every template (`/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/design.md:301-308`; `/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/tasks.md:220-226`).

That can hide a changed non-asset digest or property value. It also compounds finding 6 because a reverted website bundle may appear only as a normalized hash.

Required correction: normalize only known CDK asset hash fields or asset-path segments. Add a positive control showing that an unrelated 64-character property change remains visible in the diff.

### 8. Medium: the secret sweep does not prove the account-ID and password NFRs

Requirement 1.12 includes tracked files, commit messages, committed logs, and PR text. Task 5.10 runs the context-sensitive gitleaks rule over commits and searches the PR draft, but does not explicitly search commit messages or arbitrary tracked text for the exact sandbox account ID (`/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/requirements.md:84-87`; `/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/tasks.md:256-259`). A bare occurrence outside an ARN or account-key form can pass.

Task 5.10 also says to search for the password variable's value after task 5.9, but the design generates that variable inside the child `run.sh` process (`/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/design.md:342-347`). The caller cannot inspect that value after the process exits, so this part of the check is not executable as written.

Required correction: while each secret remains in the same shell, search the tracked tree, commit patches and messages, and PR draft for that exact value without echoing it. Keep the structural gitleaks scan as a separate control.

### 9. Medium: three requirements have incomplete checks

- Root ESLint intent: requirement 4.2 applies to root, infra, and website, but task 3.1 captures old `--print-config` output only for infra and website, and task 3.9 compares only that baseline (`/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/tasks.md:127-131,163-166`). Use a scratch root TypeScript fixture so the old and new root rule sets can be compared.
- Watch mode: task 2.3 edits `test:watch`, but no later task invokes it. Requirement 3.4 therefore has an implementation task without a check. Start it with a bounded timeout and prove Vitest enters watch mode.
- Jest removal: task 2.4 excludes `/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/packages/infra/test` from its grep even though requirement 3.5 says no other file may reference Jest (`/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/tasks.md:108-112`). Search the complete infra package and allow only the deliberate ESLint global reference.

### 10. Medium: the task plan executes an unresolved, unrequired steering-file change

The design labels changes to `/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/steering/tech.md` as “open for review” (`/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/design.md:415-423`). Tasks 1.12 and 2.6 nevertheless make those edits mandatory and cite requirements 2.8 and 11, neither of which requires steering-file changes (`/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/tasks.md:78-86,118-120`).

Required correction: resolve the decision before execution. Either add a requirement and keep the tasks, or remove the steering edits from the design and tasks.

### 11. Medium: Nx commands contradict the repository's pnpm execution convention

The task plan uses `npx nx` in checkpoints, project discovery, CI, synth, and deploy instructions, including `/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/tasks.md:90-91,154-157,210-212`. The repository's active development rules require `pnpm exec nx` and stream output for Nx tasks.

Required correction: replace every `npx nx` invocation in the design and tasks with the repository's `pnpm exec nx ... --outputStyle=stream` form, including commands embedded in `/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.github/workflows/pr-build.yml`.

## Coverage summary

No unit story or NFR is wholly absent from `/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/.kiro/specs/dependabot-20261215-01-dependency-toolchain-refresh/requirements.md`. The five named unit risks also have requirement-level responses. Findings 4 and 6 identify additional risks introduced by the chosen implementation, while findings 3, 4, 5, 8, and 9 identify requirements whose planned checks are incomplete or invalid.
