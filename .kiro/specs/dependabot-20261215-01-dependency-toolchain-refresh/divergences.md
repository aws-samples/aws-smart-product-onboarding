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
