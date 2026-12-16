# Divergences

## Step 1 checkpoint gate: clean checkout needs a build before the tests

Plan: the per-commit gate runs `pnpm install --frozen-lockfile`, then `pnpm test` and the lint
targets in a detached worktree of the commit.

Found: on a clean checkout `pnpm test` fails all six infra suites because the Lambda assets under
`packages/smart-product-onboarding/api/handlers/dist/lambda` are gitignored and only `build`
produces them; the root `postinstall` runs the Python packages' `install` target, not `build`.
The `docker` on `PATH` is a finch wrapper whose sudo call the sandbox blocks, so CDK's Python
bundling also failed until `/usr/bin` (the real docker binary, group `strunkjd-alone-docker`) came
first on `PATH`.

Done: each gate runs `pnpm install --frozen-lockfile`, `pnpm build`, then `pnpm test` and the
lint targets, all with `PATH=/usr/bin:$PATH`, then `git diff --exit-code`. Step 1's gate passed on
ff6c6a4 with 6 suites/28 tests. The build step is a gate prerequisite, not a change to the code
under test.

## Step 2 vitest configuration: three additions the design did not list

Plan: infra `vitest.config.mts` has globals, node environment, the jest `testMatch` include and
`clearMocks`; `tsconfig.dev.json` gains `types: ["node", "vitest/globals"]`; the test target runs
tsc, vitest, eslint.

Found: with only `types` set, `tsc` fails on vitest/vite declaration files (`@vitest/utils/display`,
vite's `#types/*` imports) under the project's CommonJS/node resolution; vitest's 5s default test
timeout also fails the CDK synthesis tests, which take 30-60s. The jest baseline is 6 suites and
28 tests (measured on the step 1 tree, which has the same infra sources and tests as origin/main).

Done: added `skipLibCheck: true` (declaration files only; test sources stay fully type-checked),
`testTimeout` and `hookTimeout` of 120s. The target now reports 6 files and 28 tests, matching
jest. Empty-include exits 1 and a planted type error fails tsc. The watch target's prompt was
verified by running its `vitest` command in a pseudo-TTY: `Waiting for file changes...`; Nx's TUI
hides a child watch prompt in a TTY and a non-TTY run exits after one pass, so the 60s
non-interactive form in the task cannot show the prompt.

## Step 3 root flat config and syncpack

Plan: the root flat config ignores `packages/**` and lints only the root's own files; the aligned
eslint dependency set produces no `syncpack list-mismatches` entries.

Found: after `pnpm build`, `eslint .` also linted `dist/packages/website/bundle/assets/*.js`,
which flat config does not ignore the way the old extension-only `eslint .` did. The root's
non-typed block also needed `ecmaVersion: 2022` to parse `import.meta.dirname`, plus a typescript
resolver for `eslint/config` and `typescript-eslint`, and an `eslint.config.mjs` entry in the
`import/no-extraneous-dependencies` dev-dependency allowlist. syncpack's `semverGroups` uses
`range: ""`, so caret ranges are mismatches repo-wide, on the base too (21 eslint entries).

Done: root global ignores are `packages/**`, `dist/**`, `**/dist/**`, `**/coverage/**`; the config
file lints clean and all three packages use identical eslint ranges. `pnpm lint` names the root,
infra and website targets and passes. Baseline comparison: the 16 explicit rules keep severity
and options, infra lints the same 30 files and website the same 47. The only preset differences
are new `off` entries from typescript-eslint's `@stylistic` registry and
eslint-config-prettier 10.2; `eslint 8` had no equivalent entries. Positive controls in a scratch
worktree: a trailing-space violation in infra `src` and the root config make `pnpm lint` exit 1
with both files unchanged; the infra `test` target then fixes its own `src` violation and
`git diff --exit-code` fails.

## Step 3 root project.json and package scripts

Plan: `project.json` gives the root project only a `lint` target.

Found: with `project.json` present, Nx also inferred the root `package.json` scripts as targets,
so `pnpm build` and `pnpm test` ran the root's own `build`/`test` scripts recursively and the
clean gate failed on `@aws-samples/smart-product-onboarding:build`.

Done: root `package.json` sets `"nx": {"includedScripts": []}`. `nx show project
@aws-samples/smart-product-onboarding --json` now lists only `lint`, `pnpm test` runs 7 projects,
and the clean gate passes.

## Step 4 override target outside the parent's pin

Plan: add the narrowest override that moves a vulnerable package to its first patched version
inside its parent's pinned range.

Found: the parents pin exact vulnerable versions (syncpack 13.0.4 -> minimatch 9.0.5, nx and
@nx/devkit 24.0.6 -> 10.2.5), or a range whose latest minor is still vulnerable
(@vue/language-core 2.2 -> ^9.0.3 resolves 9.0.9). The 9.x advisories are patched in 9.0.7, but
GHSA-g3hv (>=7 <11.0.1) and GHSA-c859 (>=7.4 <=11.0.7) still cover 9.0.9, and open Dependabot
alert #603 covers 11.0.6-11.0.9, so no allowed version exists inside the 9.x/10.x pins.

Done: `minimatch@>=9.0.0 <10.0.0` and `minimatch@>=10.0.0 <11.0.0` both override to
`>=11.0.10 <12.0.0` (resolves 11.0.13), the same cross-major move the old override set made.
`pnpm audit` reports no findings and `pnpm why minimatch` shows only 3.1.5, 5.1.9 and 11.0.13.
The fresh lockfile also moved prettier 3.6.2 -> 3.10.3, which failed the website and infra lint
on four source files. They were formatted with 3.10.3 and amended into the step 4 commit so
the per-commit gate runs green; no lint rule changed.

## Step 5 clean gate: serialize CDK tests on the shared host

Plan: run the per-commit gate with the default Nx and Vitest parallelism.

Found: on the shared 4-CPU host, six concurrent CDK synthesis suites each exceeded the 120s test
limit, and the website's 5s tests flaked under the same load. A single infra suite took 111s alone.

Done: the clean gate at 3251c2f passed with `NX_PARALLEL=1` and `VITEST_MAX_WORKERS=1`: install,
build, all 7 test projects, root/infra/website lint, and `git diff --exit-code`. The scheduling
change is local to the gate; no code or test configuration changed.

## Step 5 baseline install: main needs pnpm 10

Plan: install main and the branch with `pnpm install --frozen-lockfile` under the active pnpm 12.

Found: main predates the pnpm 12 move and keeps its overrides in `package.json`, which pnpm
12.29.0 and 11.29.1 reject as a frozen-lockfile config mismatch before synthesis.

Done: the baseline worktree used `pnpm@10.34.10 install --frozen-lockfile` and the same version
for `nx synth`, with AWS credential variables and `CDK_DEFAULT_ACCOUNT` unset. Main's source and
lockfile were unchanged; the branch used pnpm 12.29.0.

## Step 5 CI: infra tests need the Lambda assets built

Plan: add the infra test target to `pr-build` after the website build.

Found: the website build does not build the Python handler package, so the clean PR runner had
no `packages/smart-product-onboarding/api/handlers/dist/lambda`. All six CDK suites failed with
`CannotFindAsset`, even though local gates passed after a full build.

Done: `packages/infra/project.json` gives the test target a dependency on
`amzn-smart-product-onboarding-api-python-handlers:build`. The clean CI-fix gate passed all 28
infra tests and lint, and PR #163's `pr-build` is green.
