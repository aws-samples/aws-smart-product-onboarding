# Tasks: Dependency toolchain refresh

Spec: [requirements.md](requirements.md) and [design.md](design.md) in this folder. Unit:
[aidlc/sprints/dependabot-20261215/units/01-dependency-toolchain-refresh.md](../../../aidlc/sprints/dependabot-20261215/units/01-dependency-toolchain-refresh.md).

## Autonomy contract

Work the tasks in order without asking. Tick each box as soon as its task is done, not in a batch
at the end. Stop only for a decision that changes the unit's scope (for example, a lint rule that
can only pass by weakening it, or a template difference that changes a resource beyond the
library version) or for access you do not have (the sandbox account ID, AWS credentials, GitHub
permission to dismiss an alert). When something you derived yourself turns out wrong (a regex, a
timeout, a command flag), fix it, record it in `divergences.md` next to this file as Plan, Found,
Done, and carry on. Put scratch work under `$KIROCREW_SCRATCH`, remove every worktree and clone
you create, and never write the sandbox account ID or the temporary user's password to a file,
log, commit or PR. Stage files by explicit path. Push only the build branch, by its literal name,
in a command separate from the commit. Run Nx as `pnpm exec nx ... --output-style=stream`.

The per-commit gate used by every checkpoint below is: `git worktree add --detach
"$KIROCREW_SCRATCH/verify-<step>" <commit>`, then in that tree `pnpm install --frozen-lockfile`,
`pnpm test`, the lint check named in the checkpoint, and `git diff --exit-code` (fails if tests or
lint changed a tracked file), then `git worktree remove` it. A pass in the working tree does not
count.

## 1. Secret scanning and pnpm 12 (one commit)

- [x] 1.1 Write `.gitleaks.toml` at the repo root with `useDefault = true`, the `aws-account-id`
  rule and the placeholder-ID allowlist from design step 1.
  _Requirements: 1.1, 1.2_
- [x] 1.2 Positive control: write a fixture in `$KIROCREW_SCRATCH/gitleaks-fixture/` with one
  non-placeholder 12-digit ID per line in each of five forms (an ARN account field, `account:`,
  `account_id =`, `aws_account:`, `aws_account_id =`) and a line with a 12-digit version number.
  Run `gitleaks dir` on it with the repo config and confirm exactly the five ID lines are
  reported. Fix the regex if not.
  _Requirements: 1.3_
- [x] 1.3 Baseline: run `gitleaks git .` (full history) and `gitleaks dir .` on a clean detached
  worktree of `HEAD` with no `pnpm install`, both with the repo config. Record every finding
  (rule, file, line, commit) for the PR. Confirm each is a test fake or placeholder, then add one
  narrow allowlist entry per fake secret (path plus value or line pattern, never path or rule
  alone). Re-run both scans and confirm zero findings.
  _Requirements: 1.2_
- [x] 1.4 Add `lefthook` as a root dev dependency and write `lefthook.yml` with the `pre-commit`
  gitleaks command from design step 1, including the missing-gitleaks message.
  _Requirements: 1.4, 1.6, 1.7_
- [x] 1.5 Add the gitleaks step to `.github/workflows/pr-build.yml`: `fetch-depth: 0` on
  checkout, gitleaks 8.30.1 `linux_arm64` tarball verified against its release SHA-256 (looked
  up from the release's checksums file and pinned in the workflow), the base-commit and
  commit-count guard, and
  `gitleaks git --log-opts="$BASE..$HEAD" --config .gitleaks.toml --redact --no-banner`.
  _Requirements: 1.9, 1.10_
- [x] 1.6 Move to pnpm 12: add `"packageManager": "pnpm@12.29.0"` to the root `package.json`,
  remove the `pnpm` field, and move all 32 overrides verbatim into `pnpm-workspace.yaml` under
  `overrides:`.
  _Requirements: 2.1, 2.2, 2.5_
- [x] 1.7 Move the `.npmrc` settings into `pnpm-workspace.yaml` as `resolutionMode: highest`,
  `preferWorkspacePackages: true` and `linkWorkspacePackages: true`, drop `yes=true`, and delete
  `.npmrc`.
  _Requirements: 2.6_
- [x] 1.8 Add `allowBuilds` to `pnpm-workspace.yaml` with `true` for `@swc/core`, `esbuild`, `nx`,
  `unrs-resolver` and `lefthook`. Confirm `pnpm --version` prints 12.29.0, then run `pnpm install`
  from an empty store (`--store-dir "$KIROCREW_SCRATCH/empty-store"`, no `node_modules`). For any
  other package it reports, set an explicit `true` or `false` and note the reason for the PR.
  Repeat until install exits 0 with no `ERR_PNPM_IGNORED_BUILDS` and leaves no placeholder entry
  in `pnpm-workspace.yaml`. Confirm `pnpm config get resolutionMode` prints `highest`.
  _Requirements: 2.3, 2.4, 2.5, 2.6_
- [x] 1.9 Remove `version: '9'` from `pnpm/action-setup@v4` in `pr-build.yml`.
  _Requirements: 2.7_
- [x] 1.10 Update the README prerequisites: line 88 names pnpm 12 from `packageManager`, and line
  91 stops installing pnpm 8 (`corepack enable`, or `npm install -g pnpm@12.29.0`, on its own
  line). Change `pnpm >= 8.6.3` in `.kiro/steering/tech.md` to pnpm 12.
  _Requirements: 2.8, 2.9_
- [x] 1.11 Confirm the install in 1.8 wrote `.git/hooks/pre-commit` and that it runs lefthook. Then
  commit `.gitleaks.toml`, `lefthook.yml`, `.github/workflows/pr-build.yml`, `package.json`,
  `pnpm-workspace.yaml`, the deleted `.npmrc`, `pnpm-lock.yaml`, `README.md` and
  `.kiro/steering/tech.md` as the single step 1 commit. Confirm the commit output shows the
  lefthook gitleaks hook ran and passed.
  _Requirements: 1.5, 1.6, 1.11, 11.1, 11.2_
- [x] 1.12 Fresh-clone hook proof in `$KIROCREW_SCRATCH/hook-proof`: clone the local branch at the
  step 1 commit, confirm `pnpm --version` prints 12.29.0, run `pnpm install`, and confirm
  `.git/hooks/pre-commit` exists and is lefthook's. Stage a file with a non-placeholder
  `account_id = ...` and confirm the commit is refused. Then run `git commit` with a `PATH` that
  has no gitleaks and confirm the install message and a refusal. Remove the clone.
  _Requirements: 1.5, 1.6, 1.7, 1.8_
- [x] 1.13 Checkpoint: per-commit gate on the step 1 commit, with the infra and website `lint`
  targets as the lint check
  (`pnpm exec nx run @aws-samples/smart-product-onboarding-infra:lint --output-style=stream` and
  `pnpm exec nx run @aws-samples/smart-product-onboarding-demo-website:lint --output-style=stream`).
  _Requirements: 11.3_

## 2. Infra jest to vitest

- [x] 2.1 Record the jest baseline: in a clean detached worktree of `origin/main`, run the infra
  `test` target and note the file count and test count jest reports.
  _Requirements: 3.1_
- [x] 2.2 Add `packages/infra/vitest.config.mts` (globals, node environment, the jest `testMatch`
  as `include`, `clearMocks`) and set `"types": ["node", "vitest/globals"]` in
  `packages/infra/tsconfig.dev.json`.
  _Requirements: 3.1, 3.2_
- [x] 2.3 Change the infra `test` target in `packages/infra/project.json` to run
  `tsc --noEmit -p tsconfig.dev.json`, then `vitest run`, then the existing eslint `--fix`
  command, in sequence. Change `test:watch` to `vitest`.
  _Requirements: 3.2, 3.3, 3.4, 3.6_
- [x] 2.4 Remove `jest`, `ts-jest`, `@types/jest` and `jest-junit` from `packages/infra/package.json`,
  add `vitest` in the root's range, delete `packages/infra/jest.config.js`, and run
  `pnpm install`. Run `git grep -n -i jest -- packages/infra` and confirm it finds nothing.
  (Step 3 later adds `globals.jest` to `packages/infra/eslint.config.mjs`, the one allowed
  reference; task 3.6 re-runs this search.)
  _Requirements: 3.5_
- [x] 2.5 Run the infra `test` target and confirm vitest reports 6 files and the test count from
  2.1. Positive controls in a scratch worktree: point `include` at an empty glob and confirm the
  target fails; add a type error to one test file and confirm `tsc` fails it. Remove the scratch
  worktree.
  _Requirements: 3.1, 3.2, 3.6_
- [x] 2.6 Start `test:watch` under `timeout 60` and confirm its output contains vitest's watch
  prompt (`Waiting for file changes`) before the timeout ends it.
  _Requirements: 3.4_
- [x] 2.7 Replace Jest with Vitest in the testing line of `.kiro/steering/tech.md`, then commit
  step 2 (`packages/infra/` files, `pnpm-lock.yaml`, `tech.md`).
  _Requirements: 3.7, 11.1, 11.2_
- [x] 2.8 Checkpoint: per-commit gate on the step 2 commit, with the infra and website `lint`
  targets as the lint check.
  _Requirements: 11.3_

## 3. eslint 9 with flat config

- [x] 3.1 Before changing anything, in a clean worktree of the step 2 commit, save
  `eslint --print-config` output for one representative file per package: infra `src/main.ts`,
  one website `src/**/*.tsx` file, and for the root a scratch `lint-probe.ts` created at the
  worktree root (deleted afterwards). Also save the list of files each lint command lints. Keep
  them in `$KIROCREW_SCRATCH/eslint-baseline/`.
  _Requirements: 4.2, 4.6_
- [x] 3.2 Update the eslint dependency set in the root, infra and website `package.json` files to
  the aligned ranges in design step 3 (eslint ^9, `typescript-eslint` ^8 replacing the two
  `@typescript-eslint/*` packages, the import, prettier and resolver packages at the root's
  ranges, and `globals`). Run `pnpm install` and confirm `syncpack list-mismatches` reports none
  for these packages.
  _Requirements: 4.1, 4.5_
- [x] 3.3 Write `eslint.config.mjs` in `packages/infra` and `packages/website` from the design's
  shared shape, carrying each package's ignores, `ecmaVersion`, settings and 16 rules verbatim,
  with the prettier preset before the rules block. Delete both packages' `.eslintrc.json`.
  _Requirements: 4.1, 4.2, 4.4_
- [x] 3.4 Write the root `eslint.config.mjs` (ignores `packages/**`, a typed block for `**/*.ts`,
  a non-typed block for `**/*.{js,mjs,cjs}` with the import and prettier rules) and delete the
  root `.eslintrc.json`.
  _Requirements: 4.1, 4.2, 5.1_
- [x] 3.5 Update the lint commands: infra `lint` to `eslint --no-error-on-unmatched-pattern src test`
  (no `--fix`); add an infra `lint:fix` target with `--fix`; the infra `test` lint step to
  `eslint --fix --no-error-on-unmatched-pattern src test`. Leave the website commands unchanged.
  _Requirements: 3.3, 4.6, 5.4_
- [x] 3.6 Update references: `!/.eslintrc.json` to `!/eslint.config.mjs` in the three
  `.gitignore` files, `/.eslintrc.json` to `/eslint.config.mjs` in the three `.npmignore` files,
  and the infra `project.json` `lint` input. Confirm `git grep -n eslintrc` finds nothing outside
  `aidlc/` and `.kiro/specs/`, and that `git grep -n -i jest -- packages/infra` finds only the
  `globals.jest` line in `packages/infra/eslint.config.mjs`.
  _Requirements: 3.5, 4.4_
- [x] 3.7 Add the root `project.json` with the `lint` target from design step 3 (`eslint .`, no
  `--fix`), change the root `lint` script to
  `nx run-many --target=lint --output-style=stream --nx-bail`, and confirm
  `pnpm exec nx show projects` lists `@aws-samples/smart-product-onboarding` with only the `lint`
  target.
  _Requirements: 5.1, 5.2, 5.4_
- [x] 3.8 Run `pnpm lint`. For each new error on unchanged code, fix the code if the rule is
  right, otherwise set the rule to its v7 behaviour in the flat config. Never disable or relax a
  rule beyond what eslint 8 enforced. Record each case in `divergences.md`.
  _Requirements: 4.3_
- [x] 3.9 Compare against the 3.1 baseline for root, infra and website: the 16 explicit rules
  have the same severity and options in `eslint --print-config` (root via a fresh scratch
  `lint-probe.ts`, deleted afterwards), and each package lints the same file list. List any
  preset-level rule difference for the PR.
  _Requirements: 4.2, 4.6_
- [x] 3.10 Positive controls, in a scratch worktree of the working state, removed afterwards:
  - run `pnpm lint` and confirm its output names the root, infra and website `lint` targets;
  - add a fixable `no-trailing-spaces` violation to one infra `src` file and to the root
    `eslint.config.mjs`, run `pnpm lint` itself, and confirm a non-zero exit and that
    `git diff` still shows both planted violations unchanged;
  - with the infra violation still planted, run the infra `test` target followed by
    `git diff --exit-code` and confirm the diff check fails.
  _Requirements: 5.3, 5.4, 5.5_
- [x] 3.11 Commit step 3 (the three `eslint.config.mjs` files, deleted `.eslintrc.json` files,
  root `project.json`, and the `package.json`, `project.json`, `.gitignore`, `.npmignore` and
  `pnpm-lock.yaml` changes).
  _Requirements: 11.1, 11.2_
- [x] 3.12 Checkpoint: per-commit gate on the step 3 commit, with root `pnpm lint` as the lint
  check and the three targets visible in its output.
  _Requirements: 5.3, 11.3_

## 4. Lockfile regeneration, override trim and audit

- [x] 4.1 In `$KIROCREW_SCRATCH/override-trial` (detached worktree of the step 3 commit), empty
  `overrides:`, delete `pnpm-lock.yaml`, run `pnpm install`, and run `pnpm audit --json`.
  _Requirements: 6.2_
- [x] 4.2 For each advisory still reported, add the narrowest override that moves the package to
  its first patched version inside its parent's pinned range, run `pnpm install`, and re-audit,
  until the audit is clean or only unfixable findings remain. Record each kept override with the
  package that pins the vulnerable version and the advisory.
  _Requirements: 6.2, 6.5_
- [x] 4.3 In the trial tree, run `pnpm why cross-spawn`, `pnpm why minimatch`, `pnpm why effect`
  and `pnpm why glob`, and confirm no cross-spawn < 7.1.1, no minimatch >= 11.0.6 <= 11.0.9 and no
  effect <= 3.22.0.
  _Requirements: 6.3_
- [x] 4.4 If `pnpm why glob` shows glob <= 14.0.5: add `glob@<=14.0.5: ">=14.0.6"`, run
  `pnpm install`, confirm with `pnpm why glob` that only glob >= 14.0.6 remains, then run
  `pnpm test` and `pnpm lint` in the trial tree. If they fail, remove the override, run
  `pnpm install`, confirm `pnpm why glob` shows the earlier resolution, and note that #604 will be
  dismissed after merge (task 6.4). If glob <= 14.0.5 is absent, skip this task and say so in the
  PR.
  _Requirements: 6.4_
- [x] 4.5 On the branch, write the final override set to `pnpm-workspace.yaml`, delete
  `pnpm-lock.yaml`, run `pnpm install` once, then repeat 4.3 and `pnpm audit` on the branch and
  confirm the same result as the trial. Remove the trial worktree.
  _Requirements: 6.1, 6.2, 6.3, 6.5_
- [x] 4.6 Commit step 4 (`pnpm-workspace.yaml`, `pnpm-lock.yaml`).
  _Requirements: 11.1, 11.2_
- [x] 4.7 Checkpoint: per-commit gate on the step 4 commit with root `pnpm lint`, plus
  `pnpm audit` in the gate tree.
  _Requirements: 6.5, 11.3_

## 5. CI gaps closed and end-to-end proof

- [x] 5.1 Add three steps to `pr-build.yml` after "Build and test the website":
  `pnpm exec nx run @aws-samples/smart-product-onboarding-infra:test --output-style=stream`,
  `pnpm lint`, and the `git diff --exit-code` check from design step 5. Keep every existing step.
  Commit.
  _Requirements: 5.5, 7.1, 11.1_
- [x] 5.2 Checkpoint: per-commit gate on the step 5 commit with root `pnpm lint`.
  _Requirements: 11.3_
- [x] 5.3 `git fetch`, record `MAIN_SHA=$(git rev-parse origin/main)`, and check
  `git merge-base --is-ancestor "$MAIN_SHA" HEAD`. If it fails, rebase onto `origin/main`; if the
  new main commits touch a `package.json` or `pnpm-lock.yaml`, also redo 4.5. Re-run the per-commit
  gates for the rebased commits, record the rebase in `divergences.md`, and repeat this task.
  _Requirements: 6.6, 6.7, 8.4_
- [x] 5.4 Write `$KIROCREW_SCRATCH/template-diff/normalise.jq` from design step 5, replacing 64-hex
  runs only in asset locations. In clean worktrees at `MAIN_SHA` and the branch head, run
  `pnpm install --frozen-lockfile` and the infra `synth` target with every AWS credential variable
  and `CDK_DEFAULT_ACCOUNT` unset.
  _Requirements: 8.1_
- [x] 5.5 Normalisation controls: copy the main template, change a 64-hex value in a non-asset
  property, and confirm the normalised diff shows it. List every 64-hex run left in the normalised
  branch template with its JSON path and confirm none is an asset hash the program missed; extend
  the program if one is.
  _Requirements: 8.1, 8.3_
- [x] 5.6 Check `git merge-base --is-ancestor "$MAIN_SHA" HEAD` again (go back to 5.3 if main
  moved), then `diff -u` the normalised templates and classify every remaining difference by cause
  for the PR. Stop and ask if a difference changes a resource beyond what the library version
  explains.
  _Requirements: 8.2, 8.4_
- [x] 5.7 Sandbox access: ask the developer for the sandbox account if it has not been given in
  this chat, get credentials for it, and confirm `aws sts get-caller-identity` matches it in
  us-east-1. Read the stack outputs `ConfigurationBucket`, `UserPool` and `UserPoolClient`, and
  confirm `getBranchPrefix` is empty in both worktrees so both deploys target the stack
  `smart-product-onboarding`.
  _Requirements: 10.1_
- [x] 5.8 Write the smoke tooling in `$KIROCREW_SCRATCH/smoke/` (outside the repo): a Playwright
  script (Playwright installed there) that loads `http://127.0.0.1:4173`, waits for the sign-in
  email field, optionally signs in with credentials from environment variables and waits for the
  signed-in view, and fails on any console `error` or `pageerror`. Also write an API script that
  gets an ID token with `USER_PASSWORD_AUTH`, uploads each image of `samples/B074M5HPBD` through
  `uploadFile` and its presigned URL, and calls `generateProduct` with the object keys and
  `metadata.txt`, passing on a 200 with non-empty title and description.
  _Requirements: 9.2, 10.3_
- [x] 5.9 Website smoke on the branch: copy `s3://<ConfigurationBucket>/frontend/runtime-config.json`
  into `packages/website/public/` (already gitignored; confirm `git status` stays clean), build the
  website, run `vite preview --host 127.0.0.1 --port 4173 --strictPort`, run the Playwright script
  without sign-in, and stop the server.
  _Requirements: 9.1, 9.2_
- [x] 5.10 Write the deploy-and-smoke driver `$KIROCREW_SCRATCH/smoke/run.sh` with `set +x`, all
  output sent to `$KIROCREW_SCRATCH/smoke/run.log`, and these steps: ancestry check, deploy
  `MAIN_SHA` from its clean worktree, create the temporary Cognito user with a generated password
  held in a shell variable, set an `EXIT` trap that deletes the user and then runs the password
  sweep from design D6 (`grep -cF` counts over `run.log`, the tracked tree, and the branch commits'
  patches and messages, failing on any non-zero count), smoke run 1 (signed-in website on main's
  build, then the API script), ancestry check, deploy the branch over the same stack, smoke run 2
  on the branch's build. On a main smoke failure, stop before the branch deploy.
  _Requirements: 8.4, 10.2, 10.4, 10.5, 10.6_
- [x] 5.11 Run the driver. Afterwards confirm `admin-get-user` returns `UserNotFoundException` for
  the temporary user and that the password sweep reported zero counts, whether the smoke runs
  passed or failed. Leave the stack up.
  _Requirements: 10.2, 10.3, 10.5, 10.6, 10.7_
- [x] 5.12 Run the `aidlc-sprint-builder/aidlc-unit-completion` skill for this unit and keep its
  result for the PR.
  _Requirements: 12.1_
- [x] 5.13 Draft the PR description in `$KIROCREW_SCRATCH/pr-body.md` from `run.log` and the
  recorded results. It covers the gitleaks baseline findings and allowlist entries, the build
  allowlist and `.npmrc` decisions, the jest and vitest counts, preset-level lint differences,
  each kept override with its reason, the `pnpm audit` output, the glob outcome, the template-diff
  classification, both smoke runs, the unit-completion result, and the dropped coverage and JUnit
  output.
  _Requirements: 2.3, 6.2, 6.5, 8.2, 10.8, 12.1_
- [x] 5.14 Secrets sweep: with the account ID passed as an argument and never written to a file,
  confirm zero counts from `git grep -cF` over the tracked tree,
  `git log -p --format=%B origin/main..HEAD | grep -cF`, and `grep -cF` over
  `$KIROCREW_SCRATCH/pr-body.md`. Separately run
  `gitleaks git --log-opts="origin/main..HEAD"` with the repo config and confirm no findings.
  _Requirements: 1.12, 1.13, 10.8, NFR-4_
- [x] 5.15 Push the build branch by its literal name, then open the PR to main with
  `gh pr create --body-file "$KIROCREW_SCRATCH/pr-body.md"`.
  _Requirements: 10.8, 12.1_
- [x] 5.16 Checkpoint: watch `pr-build` on the PR until it finishes. Confirm it is green and that
  the log shows the gitleaks range guard, the gitleaks scan, the infra test, `pnpm lint` (with the
  three targets) and the `git diff --exit-code` check all ran. Fix and push again on a failure.
  _Requirements: 1.9, 1.10, 5.5, 7.1, 7.2, NFR-3_

## 6. After merge

> The developer reviews and merges the PR. The tasks below run when the build chat is resumed
> after the merge.

- [x] 6.1 Confirm the merge with `gh pr view <n> --json state,mergedAt`.
  _Requirements: 12.2_
  Evidence 2026-12-22: `gh pr view 163` reads state MERGED, mergedAt 2026-12-16T19:26:46Z, merge commit 12293be.
- [x] 6.2 Read `gh api 'repos/aws-samples/aws-smart-product-onboarding/dependabot/alerts?state=open'`
  live, repeating every 10 minutes for up to an hour while alerts remain.
  _Requirements: 12.2, NFR-1_
  Evidence 2026-12-22 16:23Z: the open-alerts read returned 0 alerts, so no repeat was needed; #601, #602, #603 and #605 read `fixed` at 2026-12-16T19:27Z and #604 returns HTTP 410 "withdrawn".
- [x] 6.3 Run `pnpm audit` on a clean worktree of `origin/main` and confirm it matches the PR's
  result.
  _Requirements: NFR-2_
  Evidence 2026-12-22: `pnpm audit` at main 12293be exited 1 (semver GHSA-rfgr-cjwv-66j6, moderate). After the close PR's semver override (commit 21b8d9f) it exits 0 with "No known vulnerabilities found", matching PR #163's result.
- [x] 6.4 If #604 is the only open alert and task 4.4 fell back, dismiss it with
  `gh api -X PATCH repos/aws-samples/aws-smart-product-onboarding/dependabot/alerts/604 -f state=dismissed -f dismissed_reason=tolerable_risk -f dismissed_comment="..."`
  giving the written reason (development only; needs an absolute `ignore` pattern and braces in the
  root path), then read the alerts again. Otherwise skip.
  _Requirements: 6.4, 12.2_
  Evidence: skipped. Task 4.4 was skipped (`pnpm why glob` empty, see Findings), so the fallback never ran; #604 now returns HTTP 410 "withdrawn". Nothing was dismissed.
- [x] 6.5 Checkpoint: zero open alerts on main. If any other alert is open, record it under
  Findings and do not mark the unit done.
  _Requirements: 12.2, 12.3, NFR-1_
  Evidence 2026-12-22: Dependabot shows 0 open alerts on main (16:23Z read), and `pnpm audit` exits 0 after commit 21b8d9f. The per-commit gate on 21b8d9f passed: frozen install, audit, build (second run), `pnpm test` on 7 projects, `pnpm lint` on 3 projects, `git diff --exit-code`.

## Findings

- Step 3 root lint scope: `eslint .` with flat config lints the gitignored `dist/` output left by
  `pnpm build`. The root config ignores `dist/**`, `**/dist/**` and `**/coverage/**` in addition to
  `packages/**`, so `pnpm lint` stays at the root's own `eslint.config.mjs`.
- Step 3 syncpack: `.syncpackrc` sets `semverGroups[].range` to `""`, so every caret range is
  already a `SemverRangeMismatch` on the base (21 eslint-related entries). Requirement 4.5's
  "no mismatches" was read as no cross-package version mismatch: all three packages now declare
  identical ranges and the eslint `HighestSemverMismatch` entries are gone. Ranges stay caret per
  design and repo convention; the remaining `SemverRangeMismatch` lines are the pre-existing
  repo-wide pattern.
- Step 3 `git grep -n eslintrc` still finds `@eslint/eslintrc` in `pnpm-lock.yaml`, an eslint
  dependency, not a config reference.
- Step 3 preset-level differences: the 16 explicit rules and the linted file lists are unchanged
  (infra 30 files, website 47). The new rule entries in `eslint --print-config` are `off` entries
  registered by typescript-eslint's `@stylistic` plugin and eslint-config-prettier 10.2; no preset
  turns on a rule eslint 8 did not enforce.
- Step 3 root project: `project.json` also made Nx infer the root package.json scripts as
  targets, so root `build`/`test` recursed. `"nx": {"includedScripts": []}` leaves only `lint`.
- Step 4 override trim: with `overrides: {}` and a fresh lockfile the audit reported only five
  minimatch advisories. Two range overrides to `>=11.0.10 <12.0.0` clear all five and alert
  #603's range; the other 30 old overrides are unneeded (cross-spawn resolves 7.1.2, effect
  3.22.6). `pnpm why glob` is empty in the regenerated tree, so task 4.4 was skipped and #604 is
  not a dismissal. Trial and branch lockfiles are byte-identical; `pnpm audit` exits 0.
- Step 4 prettier: the fresh lockfile resolved prettier 3.10.3 (was 3.6.2), whose formatting
  failed lint on four source files. All four were formatted with 3.10.3 and included in the step
  4 commit; no lint rule changed.
- Step 4 gate: the first cold `pnpm build` across all 8 projects timed out the infra CDK suites at
  the 120s test/hook limit. A rerun passed, then the full gate passed (build, 7-project test, the
  three lint targets, `pnpm audit`, `git diff --exit-code`). A cold gate in step 5 may need one
  rerun the same way.
- Step 5 template baseline: main's `package.json` pnpm overrides are not read by pnpm 12, so the
  baseline was installed with `pnpm@10.34.10 install --frozen-lockfile` and synthesized with that
  version; the branch used pnpm 12.29.0. The source and lockfile stayed unchanged.
- Step 5 CI: `infra:test` initially depended only on `compile`, so the PR job had no
  `api/handlers/dist/lambda` assets and all CDK suites failed. The test target now depends on
  `amzn-smart-product-onboarding-api-python-handlers:build`; the clean CI-fix gate and PR #163's
  `pr-build` passed.
- Close 2026-12-22 audit: `pnpm audit` on clean main 12293be reports GHSA-rfgr-cjwv-66j6
  (CVE-2026-137201, moderate, semver ReDoS in range parsing; vulnerable `>=7.0.0 <7.8.6`, also
  `<5.7.3` and `>=6.0.0 <6.3.2`). The advisory was published 2026-12-15T21:16Z, before the merge, and
  the PR's audit did not report it. The lockfile holds semver 7.7.4 and 7.8.5 (vulnerable) plus 6.3.2 and
  7.8.6 (patched); audit paths run through the website's dev dependency
  `vite-plugin-dts > @microsoft/api-extractor` (29 paths). Dependabot raised no alert for it: the
  open-alerts read returned 0. This held the unit open until the semver fix below.
- Close semver fix: GHSA-rfgr-cjwv-66j6 was published 2026-12-15 21:16Z, after the PR's audit,
  and was fixed in this close PR by the override `"semver@>=7.0.0 <7.8.6": ">=7.8.6"` in
  `pnpm-workspace.yaml`. The lockfile change is limited to semver: 7.7.4 and 7.8.5 now resolve
  to 7.8.6. In the gate tree, the first cold `pnpm build` hit the infra CDK 120s timeout
  (`api.test.ts` hook and `identity-and-branch.test.ts`) as in step 4, and a rerun passed.
