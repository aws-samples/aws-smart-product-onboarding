# Requirements: Dependency toolchain refresh

Unit: [aidlc/sprints/dependabot-20261215/units/01-dependency-toolchain-refresh.md](../../../aidlc/sprints/dependabot-20261215/units/01-dependency-toolchain-refresh.md)
(sprint `dependabot-20261215`, no `contracts.md`). Decision evidence is in
[aidlc/sprints/dependabot-20261215/elaboration-log.md](../../../aidlc/sprints/dependabot-20261215/elaboration-log.md).

## Goal

Close the four open Dependabot alerts (#602 and #605 cross-spawn, #603 minimatch, #604
glob) by moving the JavaScript toolchain forward instead of pinning around it: pnpm
12.29.0, vitest 4 for `packages/infra`, eslint 9 with flat config in the root, infra and
website packages, and one regenerated `pnpm-lock.yaml` with the 32 overrides trimmed to
what the new tree still needs. Close the CI and secret-scanning gaps that would let this
pass unchecked, and prove the result end to end with a template diff, a website smoke and
an in-place sandbox deploy.

Out of scope: `.github/dependabot.yml`, Python (uv) dependencies, lint for the Python
packages, and the website's own test runner (already vitest 4).

## Measurements (2026-12-15, worktree at `c4cd8c3`, main at `e5be4bd`)

| What | Measured |
|------|----------|
| Open Dependabot alerts (`gh api .../dependabot/alerts?state=open`) | #602 cross-spawn high, #603 minimatch low, #604 glob medium, #605 cross-spawn high; all `development` scope |
| Root `package.json` | no `packageManager`; `pnpm.overrides` has 32 entries; `lint` script is `nx run-many --target=eslint` |
| `eslint` Nx target | defined in no `project.json` (infra and website define `lint`; the root package has no `project.json`), so root `pnpm lint` lints nothing |
| Local pnpm 11.23.0 | warns `The "pnpm" field in package.json is no longer read by pnpm ... "pnpm.overrides"`, so overrides are silently dropped |
| `pr-build.yml` | `pnpm/action-setup@v4` with `version: '9'`; `actions/checkout@v4` with default (shallow) fetch; runs install, three drift checks, website `build`, infra `synth`; no infra `test`, no infra or root lint, no gitleaks |
| `.npmrc` | `resolution-mode=highest`, `prefer-workspace-packages=true`, `link-workspace-packages=true`, `yes=true` |
| README | line 88 `Pnpm >= 8.6.3`; line 91 `npm install -g pnpm@^8.15.9 aws-cdk` |
| Infra tests | six files in `packages/infra/test/`, jest globals without imports, no `jest.*` calls, no snapshots; `test` target runs `jest --passWithNoTests --updateSnapshot` then `eslint --fix`; `test:watch` runs `jest --watch`; `jest.config.js` uses ts-jest with `tsconfig.dev.json` and jest-junit to `test-reports/` |
| ESLint configs | `.eslintrc.json` in root, `packages/infra`, `packages/website`; referenced by `!/.eslintrc.json` in three `.gitignore` files, `/.eslintrc.json` in three `.npmignore` files, and infra `project.json` `lint` inputs |
| ESLint plugin versions | root: eslint-config-prettier ^10.1.8, eslint-import-resolver-typescript ^4.4.4; infra and website: ^9.1.0 and ^3.x (misaligned) |
| gitleaks 8.30.1, default rules, `gitleaks dir .` on this worktree (tracked files only; no `node_modules`, no ignored files present) | 5 findings, all fake secrets in tests: `generic-api-key` at `packages/smart-product-onboarding/product-categorization/tests/test_generate_product_handlers.py:351`, `packages/smart-product-onboarding/api/common/tests/test_handler.py:150`, `packages/smart-product-onboarding/product-categorization/tests/test_categorization_appconfig.py:196`; `jwt` at `packages/smart-product-onboarding/api/handlers/test/test_request_logging.py:27`; `aws-access-token` at `.github/ai-review/tests/test_ai_review.py:155` |
| gitleaks 8.30.1, default rules, `gitleaks git .` (full history) | 6 findings: the 5 above, plus `generic-api-key` at `packages/api/handlers/typescript/test/generate-product.test.ts:205` (commit `8ca4cbeb`), a file since deleted. This explains the log's count of 6: it came from a history scan, not a tree scan |
| gitleaks default rules vs account IDs (log, Q8 probe) | `account: "<12 digits>"` and `aws_account_id = <12 digits>` not detected; a custom rule caught both and an ARN, and ignored a 12-digit version |
| gitleaks 8.30.1, defaults plus a probe `aws-account-id` rule (ARN account field, or 12 digits after `account`, `account_id`, `aws_account`, `aws_account_id`) | `gitleaks dir .`: 9 account-ID hits, all placeholders (`000000000000` ×8, `111111111111` ×1) in Python test files. `gitleaks git .`: the same plus `123456789012` (the AWS documentation example ID) in the deleted `packages/api/handlers/typescript/test/api-gateway-event.ts:35`. The log's probe counted 10 with a different regex; the committed rule's own scan is the baseline (requirement 1.2) |
| pnpm 12.29.0 trial install (log, Q6 probe) | overrides in `pnpm-workspace.yaml` honoured; lockfile stays `lockfileVersion: '9.0'`; exits 1 with `ERR_PNPM_IGNORED_BUILDS` for @swc/core, esbuild, nx, unrs-resolver |
| Trial resolution with vitest + eslint 9, overrides removed (log, Q5) | `pnpm audit` leaves only minimatch 9.0.5 / 9.0.9 / 10.2.5 (pinned exactly by syncpack 13, @vue/language-core 2.2, nx 24 / @nx/devkit); glob gone |

## Requirements

### 1. Secret scanning before every commit and in CI

**User story:** As a maintainer, I want every commit and every PR scanned for secrets and
AWS account IDs with one shared config, so that the sandbox account ID and real
credentials never reach the public repository.

- 1.1 THE SYSTEM SHALL carry a repo-root `.gitleaks.toml` that extends the gitleaks default
  rules and adds an `aws-account-id` rule matching an account ID in the account field of an
  ARN, or a 12-digit value after an `account`, `account_id` or `aws_account` key.
- 1.2 THE baseline SHALL be the findings gitleaks 8.30.1 reports with the committed
  `.gitleaks.toml` minus its allowlist, from two scans: `gitleaks git .` over the full history,
  and `gitleaks dir .` over a clean `git worktree add --detach` checkout of the branch with no
  `pnpm install` run. The build SHALL record that exact finding list (rule, file, line, commit)
  in the PR description, confirm each is a test fake or placeholder, and allowlist each with one
  narrow entry: placeholder IDs by value (`000000000000`, `000000000001`, `111111111111`,
  `555555555555`, and `123456789012`, the AWS documentation example found in history), and each
  fake secret by its path plus its value or line pattern. No allowlist entry SHALL match by path
  alone or by rule alone. With the allowlist in place both scans SHALL report no findings.
- 1.3 WHEN the rule is tested against a fixture holding a non-placeholder ID in each of five
  forms, one per line (an ARN account field, `account:` key, `account_id =` key, `aws_account:`
  key and `aws_account_id =` key) THE SYSTEM SHALL report each of the five, and SHALL NOT report
  a 12-digit version number. The fixture lives outside the repository.
- 1.4 THE root package SHALL have `lefthook` as a dev dependency and a `lefthook.yml` whose
  `pre-commit` hook runs `gitleaks git --pre-commit --staged` with the repo config.
- 1.5 WHEN `pnpm install` runs in a clone THE SYSTEM SHALL install the lefthook `pre-commit` Git
  hook through lefthook's postinstall script (allowed by requirement 2.3), with no extra command
  for the contributor to run.
- 1.6 WHEN anyone commits in a clone where `pnpm install` has run THE SYSTEM SHALL run that hook,
  and IF gitleaks reports a finding THEN the commit SHALL NOT be made.
- 1.7 IF `gitleaks` is not on PATH THEN the hook SHALL fail the commit with a message saying how
  to install gitleaks, and SHALL NOT skip silently.
- 1.8 THE hook SHALL be proven in a fresh clone of the step 1 commit (outside the working tree,
  removed afterwards), installing with the pnpm that `packageManager` selects (12.29.0, checked
  with `pnpm --version` in the clone): after `pnpm install` the `pre-commit` hook is present and
  managed by lefthook;
  staging a file with a synthetic non-placeholder account ID blocks the commit; and with gitleaks
  removed from PATH the commit is blocked with the install message from 1.7.
- 1.9 WHEN `pr-build` runs THE SYSTEM SHALL check out enough history to contain the PR's base
  commit and every PR commit, run gitleaks with the repo config over exactly the base-to-head
  range, and fail the job on any finding.
- 1.10 BEFORE gitleaks runs in `pr-build` THE step SHALL check that the base commit exists locally
  and that the number of commits in the base-to-head range equals the PR's commit count, and
  SHALL fail the job if either check fails, so a shallow or truncated history cannot scan less
  than the PR.
- 1.11 THE gitleaks config, lefthook hook and `pr-build` step SHALL land in the first commit of the
  branch, together with the pnpm 12 change (requirement 11.1). The hook SHALL be installed in the
  working tree before that commit is made, so the hook scans the first commit and every later one.
- 1.12 THE SYSTEM SHALL keep the sandbox account ID out of every tracked file, commit message, log
  committed to the repo, and PR text.
- 1.13 BEFORE the PR is opened THE build SHALL search for the exact sandbox account ID in the
  tracked tree, in every branch commit's patch and message, and in the PR description draft,
  printing only match counts, and every count SHALL be zero. This is separate from the gitleaks
  scan, which only matches the ARN and account-key forms.

### 2. pnpm 12

**User story:** As a contributor, I want the repo to pin its pnpm version, so that every
install, mine and CI's, resolves with the same pnpm and honours the overrides.

- 2.1 THE root `package.json` SHALL declare `"packageManager": "pnpm@12.29.0"` and SHALL NOT carry
  a `pnpm` field.
- 2.2 THE overrides SHALL live in `pnpm-workspace.yaml` under `overrides:`.
- 2.3 THE `pnpm-workspace.yaml` SHALL allow build scripts for exactly the packages the install
  needs: @swc/core, esbuild, nx, unrs-resolver, lefthook, plus any other the install reports as
  ignored, each with a reason recorded in the PR description.
- 2.4 WHEN `pnpm install` runs from an empty store and no `node_modules` THE SYSTEM SHALL complete
  with exit 0 and no `ERR_PNPM_IGNORED_BUILDS`.
- 2.5 WHEN a contributor runs `pnpm install` with a pnpm that honours `packageManager` THE SYSTEM
  SHALL run pnpm 12.29.0.
- 2.6 FOR each `.npmrc` key (`resolution-mode`, `prefer-workspace-packages`,
  `link-workspace-packages`, `yes`) THE build SHALL check whether pnpm 12 still reads it from
  `.npmrc`; IF not THEN it SHALL move to `pnpm-workspace.yaml` in its pnpm 12 spelling, or be
  dropped with a reason when pnpm 12 has no equivalent. The effective resolution mode SHALL stay
  `highest`.
- 2.7 WHEN `pr-build` runs THE SYSTEM SHALL install pnpm with the version taken from
  `packageManager`, with no `version:` input on `pnpm/action-setup`.
- 2.8 THE README prerequisites SHALL name pnpm 12 (line 88) and the install command (line 91)
  SHALL stop installing pnpm 8, using Corepack or `npm install -g pnpm@12.29.0`.
- 2.9 THE steering file `.kiro/steering/tech.md` SHALL name pnpm 12 in place of `pnpm >= 8.6.3`,
  so agents working in the repo are not told the old version.

### 3. Infra tests on vitest 4

**User story:** As a maintainer, I want `packages/infra` on the same test runner as the root
and website, so that jest 29 and its vulnerable dependency tree leave the repo.

- 3.1 WHEN the infra `test` target runs THE SYSTEM SHALL run all six `packages/infra/test/*.test.ts`
  files with vitest 4 and report six passing files, with the same test count as jest reports on
  main.
- 3.2 THE infra test files SHALL keep working with their current unimported `describe`, `test`
  and `expect` (vitest globals), or import them explicitly; either way the type check of the
  test files SHALL pass.
- 3.3 THE infra `test` target SHALL still run eslint over `src` and `test` after the tests, as it
  does today.
- 3.4 THE `test:watch` target SHALL run vitest in watch mode.
- 3.5 jest, ts-jest, @types/jest, jest-junit and `packages/infra/jest.config.js` SHALL be removed
  from `packages/infra`, and no file in `packages/infra` SHALL reference jest, apart from the
  `globals.jest` entry in `packages/infra/eslint.config.mjs`. `--updateSnapshot` is dropped
  because the suite has no snapshots.
- 3.6 IF a vitest run collects zero test files THEN the target SHALL fail.
- 3.7 THE steering file `.kiro/steering/tech.md` SHALL name Vitest in place of Jest as the testing
  framework.

### 4. ESLint 9 with flat config

**User story:** As a maintainer, I want eslint 9 and typescript-eslint 8 in every package that
lints, so that eslint 8 (end of life) and its glob 7 and cross-spawn tree leave the repo.

- 4.1 THE root, `packages/infra` and `packages/website` SHALL each lint with eslint 9 from an
  `eslint.config.mjs` flat config, using typescript-eslint 8.
- 4.2 EACH flat config SHALL keep the rule intent of the `.eslintrc.json` it replaces: the same
  plugins (import, prettier, typescript-eslint), the same explicitly set rules at the same
  severities, the same ignores and the same file scope.
- 4.3 WHERE eslint 9 or typescript-eslint 8 defaults flag existing code THE build SHALL fix the
  code when the rule is right, and otherwise set the rule to its eslint 8 behaviour in the flat
  config; it SHALL NOT disable or relax a rule beyond what eslint 8 enforced.
- 4.4 THE three `.eslintrc.json` files SHALL be removed, and their references in the three
  `.gitignore` files, the three `.npmignore` files and infra `project.json` `lint` inputs SHALL
  point at `eslint.config.mjs`.
- 4.5 THE eslint plugin, config and resolver versions (eslint, typescript-eslint,
  eslint-plugin-import, eslint-plugin-prettier, eslint-config-prettier,
  eslint-import-resolver-typescript) SHALL be the same range in root, infra and website, and
  syncpack SHALL report no mismatch for them.
- 4.6 THE infra and website lint commands SHALL drop flags eslint 9 removed (such as `--ext`) and
  lint the same files they lint today.

### 5. Root `pnpm lint` lints every package

**User story:** As a contributor, I want `pnpm lint` to lint the whole repo, so that a passing
lint means something.

- 5.1 THE root package SHALL have a `lint` Nx target that lints the root's own files with the root
  flat config.
- 5.2 THE root `lint` script SHALL run `nx run-many --target=lint`.
- 5.3 WHEN a contributor runs `pnpm lint` THE output SHALL show the root, infra and website `lint`
  targets each ran, and the command SHALL exit non-zero if any of them reports an error.
- 5.4 THE `lint` targets SHALL NOT modify files: the root, infra and website `lint` targets run
  eslint without `--fix`, and fixing is left to explicit `lint:fix` targets (website already has
  one; infra gains one). The infra `test` target keeps its `eslint --fix` step, as the unit
  requires (requirement 3.3).
- 5.5 WHEN a local per-commit gate or `pr-build` has run tests and lint THE gate SHALL fail if any
  tracked file differs from the commit (`git diff --exit-code`), so a fix applied by the infra
  `test` target's `--fix` step cannot turn a lint failure into a pass.

### 6. Regenerated lockfile, trimmed overrides, clean audit

**User story:** As a maintainer, I want one fresh lockfile and only the overrides the tree still
needs, so that stale pins stop hiding real versions and the alerts close.

- 6.1 THE lockfile SHALL be regenerated from scratch once, after requirements 2-5 are in place, by
  deleting `pnpm-lock.yaml` and running `pnpm install`. Earlier commits carry the incremental
  lockfile update that `pnpm install` makes for their own manifest changes (requirement 11.2);
  only this step discards the old resolutions.
- 6.2 `pnpm-workspace.yaml` SHALL carry only the overrides the regenerated tree needs for
  `pnpm audit` to be clean (expected: the minimatch ranges pinned exactly by nx 24,
  @vue/language-core 2.2 and syncpack 13). Each remaining override SHALL have a one-line reason
  in the PR description, and each removed one SHALL be shown as unneeded by the audit.
- 6.3 THE regenerated tree SHALL contain no cross-spawn < 7.1.1, no minimatch in a range the open
  alert covers (>= 11.0.6 <= 11.0.9), and no effect <= 3.22.0.
- 6.4 IF glob <= 14.0.5 is still in the tree THEN the build SHALL add an override to glob >= 14.0.6,
  run `pnpm install`, confirm with `pnpm why glob` that no glob <= 14.0.5 remains, and only then
  run lint and tests. IF lint or tests break under it THEN the build SHALL remove the override,
  reinstall, and dismiss alert #604 on GitHub with a written reason (development only;
  exploitation needs an absolute `ignore` pattern and braces in the root path).
- 6.5 WHEN `pnpm audit` runs on the branch THE SYSTEM SHALL report no findings, or the PR SHALL
  name each remaining finding with its reason.
- 6.6 IF another dependency change lands on main before merge THEN the build SHALL regenerate the
  lockfile on top of it rather than hand-merge `pnpm-lock.yaml`.
- 6.7 IF `origin/main` gains any commit after the branch point THEN the build SHALL rebase the
  branch onto it, whatever files the commit touches, and repeat the checkpoints the rebase
  affects.

### 7. CI runs infra tests and repo-wide lint

**User story:** As a reviewer, I want `pr-build` to run the infra tests and every package's lint,
so that a green build covers the changes in this unit.

- 7.1 WHEN `pr-build` runs THE SYSTEM SHALL run the infra `test` target and root `pnpm lint`, and
  fail the job if either fails or if either leaves a tracked file changed (requirement 5.5). New
  Nx steps use the repository's `pnpm exec nx ... --output-style=stream` form.
- 7.2 WHEN the branch's PR runs `pr-build` THE run SHALL be green with every step listed in the
  measurements still present.

### 8. CDK template diff, main vs branch

**User story:** As a reviewer, I want to see how the regenerated lockfile changes the synthesized
CloudFormation, so that runtime changes from `aws-cdk-lib` and the website bundle are explained.

- 8.1 WHEN the branch is ready THE build SHALL synthesize the CDK app on main and on the branch and
  diff the templates with asset hashes normalised. Normalisation SHALL replace hashes only in
  known CDK asset locations (asset S3 object keys, container image tags, `aws:asset:*` metadata
  and BucketDeployment source keys), not every 64-character hex string.
- 8.3 A positive control SHALL show that a 64-character hex value changed in a property outside
  those locations still appears in the normalised diff.
- 8.4 THE main side of the diff and the main deploy (requirement 10.2) SHALL use one recorded
  `origin/main` commit, and the branch SHALL contain that commit (`git merge-base --is-ancestor`)
  both before the synth comparison and immediately before each deploy. IF main has moved THEN
  requirement 6.7 applies and the comparison restarts on the new commit.
- 8.2 THE PR description SHALL list every remaining difference with its cause, or state that none
  remain.

### 9. Website headless smoke

**User story:** As a reviewer, I want the built website loaded in a real browser, so that a broken
bundle from the new runtime dependency versions shows before deploy.

- 9.1 WHEN the website is built on the branch THE build SHALL copy the sandbox stack's
  `runtime-config.json` from its configuration bucket into `packages/website/public/`, without
  committing it.
- 9.2 WHEN a headless browser loads the site under `vite preview` THE sign-in page SHALL render and
  the console SHALL show no errors.

### 10. Sandbox deploy, main then branch

**User story:** As a maintainer, I want the branch deployed over a stack built from main, so that
the upgrade path a real deployer takes is proven.

- 10.1 THE developer SHALL supply the sandbox account at deploy time; the deploy targets that
  account in us-east-1, where the stack already runs.
- 10.2 WHEN the branch is ready THE build SHALL deploy main to the sandbox stack, run the smoke
  calls, update the same stack in place to the branch, and run the smoke calls again.
- 10.3 THE smoke calls SHALL check that the website loads and that a product is generated from a
  `samples/` item through the API.
- 10.4 WHEN the smoke calls need a signed-in user THE build SHALL create a temporary user in the
  stack's Cognito user pool with a generated password held only in the build shell, sign in with
  it, and delete the user once both smoke runs finish.
- 10.5 IF a smoke run fails THEN the temporary user SHALL still be deleted.
- 10.6 THE password SHALL NOT be written to any file, log or PR. Before it exits, the process that
  generated the password SHALL search its own smoke log, the tracked tree and every branch
  commit's patch and message for the password value, printing only match counts, and SHALL fail
  if any count is non-zero. The PR description is written afterwards from that log only.
- 10.7 THE stack SHALL stay up after the run.
- 10.8 THE results of requirements 8-10 SHALL go in the PR description, with the account ID left
  out.

### 11. Commit order

**User story:** As a reviewer, I want one commit per step, each green locally, so that a red CI run
points at the commit that broke it.

- 11.1 THE branch SHALL carry exactly one commit for each of: gitleaks and pnpm 12; infra vitest;
  eslint 9; lockfile regeneration and override trim; CI infra test and lint. Requirements 8-10 add
  no commit.
- 11.2 EVERY commit SHALL be installable from a clean checkout: a commit that changes any
  `package.json` or `pnpm-workspace.yaml` SHALL include the `pnpm-lock.yaml` that `pnpm install`
  writes for those manifests, without deleting the lockfile (that happens only in 6.1).
- 11.3 EACH commit SHALL be proven green in a clean `git worktree add --detach <commit>` checkout
  outside the working tree (removed afterwards), not in the working tree the change was made in:
  `pnpm install --frozen-lockfile` exits 0, then root `pnpm test` passes, then the lint check
  passes, then `git diff --exit-code` shows no tracked change (requirement 5.5). The lint check is
  root `pnpm lint` from the commit that adds requirement 5 onward, and the infra and website
  `lint` targets before it.

### 12. Unit lifecycle gates

**User story:** As the sprint owner, I want the unit's own completion gates run and recorded, so
that the merge and the alert outcome are checked rather than assumed.

- 12.1 BEFORE the PR is merged THE build SHALL run the `unit-completion` check the unit file names,
  and record its result in the PR description.
- 12.2 AFTER the PR merges THE build SHALL read the open Dependabot alerts on main live (GitHub API)
  and record the result: zero open alerts, or #604 as the only open alert until it is dismissed
  with the written reason from 6.4, after which a second live read shows zero open alerts.
- 12.3 IF the post-merge read shows any other open alert THEN the build SHALL report it as a
  finding rather than mark the unit done.

## Non-functional requirements

- NFR-1 (security outcome): After merge, main has zero open Dependabot alerts, or #604 is dismissed
  with its reason.
- NFR-2 (supply chain): `pnpm audit` on main reports no findings, or each is named with its reason
  in the PR. This covers effect 3.21.0 (high, via syncpack), which `pnpm audit` reports and
  Dependabot does not.
- NFR-3 (CI): `pr-build` is green; root `pnpm test` and `pnpm lint` pass locally under pnpm 12, and
  the `pnpm lint` output shows the root, infra and website lint targets each ran.
- NFR-4 (secrets): No tracked file, commit or PR text contains the sandbox account ID or the
  temporary user's password.
- NFR-5 (scope of runtime change): Lambda code (Python and Docker images) is not changed by this
  unit; any runtime change reaches users only through the website bundle and the synthesized
  templates, both covered by requirements 8-10.

## Requirements coverage check: Dependency toolchain refresh

This table traces each source item to the requirements that state it. The check that proves
each requirement is traced in `tasks.md`; this table does not claim verification.

| Source | Item | Covered | Notes |
|--------|------|---------|-------|
| Unit header | Run unit-completion before merge | ✅ | 12.1 |
| User Story | Install with pnpm 12.29.0 via `packageManager`, overrides from `pnpm-workspace.yaml` | ✅ | 2.1, 2.2, 2.5 |
| User Story | `pr-build` takes pnpm from `packageManager`; build scripts allowed only for the listed packages plus any reported | ✅ | 2.3, 2.4, 2.7 |
| User Story | Infra `test` runs six files with vitest 4; jest stack and `jest --watch` removed | ✅ | 3.1, 3.4, 3.5 |
| User Story | eslint 9 flat config + typescript-eslint 8 in root, infra, website, rule intent kept, ignore/input refs updated | ✅ | 4.1, 4.2, 4.4 |
| User Story | Fresh lockfile; only needed overrides, each with a reason | ✅ | 6.1, 6.2 |
| User Story | glob <= 14.0.5 fallback: override, else dismiss #604 with reason | ✅ | 6.4 |
| User Story | Root `pnpm lint` runs every package's `lint` including a new root target | ✅ | 5.1-5.3 |
| User Story | `pr-build` runs infra `test` and root `pnpm lint` | ✅ | 7.1 |
| User Story | Template diff main vs branch, asset hashes normalised, differences explained | ✅ | 8.1, 8.2 |
| User Story | Website headless smoke under `vite preview` with uncommitted `runtime-config.json` | ✅ | 9.1, 9.2 |
| User Story | Sandbox deploy main, smoke, in-place update to branch, smoke; stack stays up | ✅ | 10.1-10.3, 10.7 |
| User Story | Temporary Cognito user, password only in shell, deleted even on failure | ✅ | 10.4-10.6 (10.6 includes the in-process password sweep) |
| User Story | Sandbox account ID out of tracked files, commits, PR text | ✅ | 1.12, 1.13, 10.8, NFR-4 |
| User Story | `.gitleaks.toml` with defaults, account-ID rule, placeholder and test-fake allowlist; current tree clean | ✅ | 1.1-1.3; baseline command, scope and per-finding allowlist fixed in 1.2 (the unit's count of 6 is the full-history count, see Measurements) |
| User Story | lefthook `pre-commit` runs gitleaks; finding blocks commit | ✅ | 1.4, 1.6 |
| User Story | Hook installed by lefthook's postinstall, which is on the pnpm 12 build allowlist | ✅ | 1.5, 2.3; fresh-clone proof in 1.8 |
| User Story | Hook fails with install message when gitleaks is missing | ✅ | 1.7, 1.8 |
| User Story | `pr-build` runs gitleaks over the PR's commits | ✅ | 1.9, 1.10 (history depth and range check) |
| NFR | Zero open alerts after merge, or #604 dismissed | ✅ | NFR-1, 6.3, 6.4; live post-merge read in 12.2, 12.3 |
| NFR | `pnpm audit` clean or explained, incl. effect 3.21.0 | ✅ | NFR-2, 6.3, 6.5 |
| NFR | `pr-build` green; local `pnpm test`/`pnpm lint` pass; lint output shows three targets | ✅ | NFR-3, 5.3, 7.2 |
| Risk | typescript-eslint 8 / eslint 9 defaults flag code; fix or match old setting, never weaken | ✅ | 4.3 |
| Risk | pnpm 12 may stop reading `.npmrc` keys | ✅ | 2.6 |
| Risk | Unapproved build script fails install; prove allowlist from empty store | ✅ | 2.3, 2.4 |
| Risk | Infra tests use jest globals; infra `test` also runs `eslint --fix` | ✅ | 3.2, 3.3 |
| Risk | Red CI on a large diff hides the cause; one commit per bolt, each green | ✅ | 11.1-11.3; each commit carries its incremental lockfile and is proven in a clean checkout, while the from-scratch regeneration happens once (6.1) |
| Risk (review) | Shallow CI checkout scans less than the PR or fails for a missing base | ✅ | 1.9, 1.10 |
| Risk (review) | `eslint --fix` rewrites a violation and a gate reports green | ✅ | 5.4, 5.5, 7.1, 11.3 |
| Risk (review) | Branch deployed over a newer main it does not contain, rolling back main's change in the sandbox | ✅ | 6.7, 8.4 |
| Risk (review) | Broad hash normalisation hides a real property change | ✅ | 8.1, 8.3 |
| Risk (review) | Bare account ID outside the ARN and key forms escapes the gitleaks rule | ✅ | 1.13 |
| Decision | Design review: update `.kiro/steering/tech.md` for pnpm 12 and Vitest | ✅ | 2.9, 3.7 |
| Decision | Q1: try glob override, fall back to dismissing #604 | ✅ | 6.4 |
| Decision | Q2: infra jest to vitest | ✅ | Req 3 |
| Decision | Q3: eslint 8 to 9, flat config, typescript-eslint 8 | ✅ | Req 4 |
| Decision | Q4: no `dependabot.yml` | ✅ | Goal, out of scope |
| Decision | Q5: regenerate lockfile, trim overrides, reason per override | ✅ | 6.1, 6.2 |
| Decision | Q6: pnpm 12.29.0, overrides and allowlist in `pnpm-workspace.yaml`, CI and README updated | ✅ | Req 2 |
| Decision | Topology: single unit, one lockfile regeneration, regenerate rather than hand-merge | ✅ | 6.1, 6.6, 11.1 |
| Decision | Q7: all four end-to-end checks, always deploy | ✅ | Reqs 7-10 |
| Decision | Q8: developer's sandbox in us-east-1, supplied at deploy time, stack kept, ID never committed | ✅ | 10.1, 10.7, 1.12 |
| Decision | Q9: gitleaks before each commit and in `pr-build`, replacing the 12-digit guard | ✅ | 1.6, 1.9 |
| Decision | Q10: lefthook as hook manager, committed first | ✅ | 1.4, 1.11 |
| Decision | VALIDATE: temporary Cognito test user; uncommitted runtime config for the smoke | ✅ | 10.4, 9.1 |

Result: every source item maps to at least one requirement ✅. Verification of each requirement
is traced in `tasks.md`.
