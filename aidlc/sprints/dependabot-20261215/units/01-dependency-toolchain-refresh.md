# Unit: Dependency toolchain refresh

Before merging this unit, run unit-completion.

**Description:** Close the four open Dependabot alerts (#602 and #605 cross-spawn, #603
minimatch, #604 glob) by moving the JavaScript toolchain forward rather than pinning
around it. The repo moves to pnpm 12.29.0, `packages/infra` tests move from jest 29 to
vitest 4, eslint moves from 8 to 9 with flat config in the root, infra and website
packages, and `pnpm-lock.yaml` is regenerated once against the final dependency set,
with the 32 `pnpm.overrides` entries trimmed to the ones that set still needs. The four
alerts are development-only, but the fresh lockfile also moves runtime dependencies
within their ranges (the website bundle and `aws-cdk-lib`); Lambda code is Python and
Docker images and is not affected. Because CI does not exercise most of this today, the
unit also closes the gaps that would let it pass unchecked: `pnpm lint` and CI run every
package's lint and the infra tests, gitleaks runs before every commit through lefthook and
in `pr-build`, and the change is proven end to end with a template diff, a website smoke
and an in-place sandbox deploy.

**Out of scope:** `.github/dependabot.yml` (scheduled version updates), Python (uv)
dependencies, and lint for the Python packages.

**Bounded Context Rationale:** One unit because every change edits the root
`package.json` and `pnpm-lock.yaml`, and the override trim is only meaningful against
the final tree. Splitting into parallel streams was considered (Strategy D) and dropped:
the vitest and eslint pieces are small, and each split costs a lockfile regeneration, a
rebase-and-regenerate for the second merge, and a repeat of the override check.

**User Stories:**

- WHEN a contributor runs `pnpm install` with a pnpm that honours `packageManager` (pnpm
  11.23 was seen switching versions this way on 2026-12-15) THE SYSTEM SHALL install with
  pnpm 12.29.0, selected by `"packageManager": "pnpm@12.29.0"` in the root `package.json`,
  and read overrides from `pnpm-workspace.yaml`.
- WHEN `pr-build` runs THE SYSTEM SHALL install with the pnpm version taken from
  `packageManager` (no separate `version:` in `.github/workflows/pr-build.yml`) and succeed
  with build scripts allowed only for @swc/core, esbuild, nx, unrs-resolver and lefthook, plus
  any others the install reports.
- WHEN the infra `test` target runs THE SYSTEM SHALL run the six `packages/infra/test/*.test.ts`
  files with vitest 4, with jest, ts-jest, @types/jest, jest-junit and `jest.config.js` removed
  and the `jest --watch` target replaced.
- WHEN lint runs in the root, infra or website package THE SYSTEM SHALL use eslint 9 with an
  `eslint.config.mjs` flat config and typescript-eslint 8, keeping each package's current rule
  intent, with `.eslintrc.json` files and their `.gitignore` / `.npmignore` / `project.json`
  input references updated.
- WHEN the work is done THE SYSTEM SHALL have a freshly regenerated `pnpm-lock.yaml`, and
  `pnpm-workspace.yaml` SHALL carry only the overrides the regenerated tree still needs
  (expected: the minimatch ranges pinned exactly by nx 24, @vue/language-core 2.2 and
  syncpack 13), each with a one-line reason in the PR description.
- IF glob <= 14.0.5 is still in the tree after the upgrades THEN THE SYSTEM SHALL try an override
  to glob >= 14.0.6 and, if lint or tests break under it, dismiss alert #604 on GitHub with a
  written reason (dev-only, needs an absolute `ignore` pattern and braces in the root path).
- WHEN a contributor runs root `pnpm lint` THE SYSTEM SHALL run the `lint` target of every
  package that has an eslint config, including a new `lint` target for the root package.
  Today the root script runs `nx run-many --target=eslint`, which matches no project and
  lints nothing.
- WHEN `pr-build` runs THE SYSTEM SHALL also run the infra `test` target and root `pnpm lint`,
  so a red lint or infra test in any package fails the PR.
- WHEN the branch is ready THE SYSTEM SHALL synthesize the CDK app on main and on the branch and
  diff the templates with asset hashes normalised, and the PR SHALL list every remaining
  difference with its cause.
- WHEN the website is built on the branch THE SYSTEM SHALL pass a headless browser smoke against
  `vite preview`, using the sandbox stack's `runtime-config.json` copied from its configuration
  bucket into `public/` (not committed): the sign-in page renders and the console shows no
  errors.
- WHEN the branch is ready THE SYSTEM SHALL redeploy main to the developer's sandbox account in
  us-east-1 (which already runs the stack), run the smoke calls (website loads; a product is
  generated from a `samples/` item through the API), then update the same stack in place to the
  branch and run the smoke calls again. The developer supplies the account at deploy time; the
  stack stays up afterwards.
- WHEN the smoke calls need a signed-in user THE SYSTEM SHALL create a temporary user in the
  sandbox stack's Cognito user pool, with a generated password held only in the build chat's
  shell, sign in with it, and delete the user once both smoke runs finish. IF a smoke run
  fails THEN the user SHALL still be deleted. The password SHALL NOT be written to any file,
  log or PR.
- THE SYSTEM SHALL keep the sandbox account ID out of every tracked file, commit and PR text.
- THE SYSTEM SHALL carry a repo `.gitleaks.toml` that extends the gitleaks default rules with an
  AWS account-ID rule (an account ID in an ARN, or a 12-digit value after an `account`,
  `account_id` or `aws_account` key) and allowlists the existing test placeholders
  (`000000000000`, `000000000001`, `111111111111`, `555555555555`) and the six fake secrets in
  test files that the default rules flag today, so a scan of the current tree reports nothing.
- WHEN anyone commits in a clone where `pnpm install` has run THE SYSTEM SHALL run
  `gitleaks git --pre-commit --staged` with that config through a lefthook `pre-commit` hook
  (`lefthook` as a root dev dependency, hooks in `lefthook.yml`, installed by lefthook's
  postinstall, which is added to the pnpm 12 build allowlist), and IF it reports a finding THEN
  the commit SHALL NOT be made until the finding is removed.
- IF `gitleaks` is not on PATH THEN the hook SHALL fail with a message saying how to install it,
  rather than skip.
- WHEN `pr-build` runs THE SYSTEM SHALL run gitleaks over the PR's commits with the repo config
  and fail on any finding.

**NFRs:**

- Zero open Dependabot alerts on main after merge, or #604 dismissed with its reason.
- `pnpm audit` reports no findings, or each remaining finding is named with its reason in the
  PR. This covers effect 3.21.0 (high, via syncpack), which `pnpm audit` reports but
  Dependabot does not.
- `pr-build` green; root `pnpm test` and `pnpm lint` pass locally under pnpm 12, and the
  `pnpm lint` output shows the root, infra and website lint targets each ran.

**Risks:**

- typescript-eslint 8 and eslint 9 defaults may flag existing code — fix the code where the
  rule is right, otherwise match the old rule setting in the flat config; do not weaken rules
  beyond what eslint 8 enforced.
- pnpm 12 may stop reading `.npmrc` keys (`resolution-mode=highest`,
  `prefer-workspace-packages`, `link-workspace-packages`) — check each and move it to
  `pnpm-workspace.yaml` if needed.
- pnpm 12 fails install on any unapproved build script (`ERR_PNPM_IGNORED_BUILDS`) — the
  allowlist must be complete, proven by a clean install from an empty store.
- infra tests use jest globals (`describe`, `test`, `expect`) without imports, and the infra
  `test` target also runs `eslint --fix` — keep both working under vitest.
- A red CI run on a large diff hides which change broke it — keep one commit per bolt, each
  passing lint and tests locally before the next.

**Dependencies:** None (foundational unit)

**Suggested Bolts:**

- Bolt 1: gitleaks first, then pnpm 12 — `.gitleaks.toml` with the account-ID rule and test
  allowlist, scan of the current tree clean, lefthook with a gitleaks `pre-commit` hook, and the
  `pr-build` gitleaks step, committed before
  anything else so every later commit is scanned; then `packageManager`, overrides and build allowlist moved to
  `pnpm-workspace.yaml`, `.npmrc` keys checked, `pr-build.yml` version source, README line 91
  (`npm install -g pnpm@^8.15.9 aws-cdk`).
- Bolt 2: infra jest → vitest — config, `project.json` test and watch targets, dev
  dependencies.
- Bolt 3: eslint 8 → 9 — flat config in root, infra and website, typescript-eslint 8, aligned
  plugin and resolver versions, `project.json` lint inputs, a root `lint` target, and root
  `pnpm lint` pointed at `--target=lint`.
- Bolt 4: lockfile regeneration and override trim — delete and regenerate `pnpm-lock.yaml`,
  trim overrides, `pnpm audit`, glob fallback if needed, alert check after merge.
- Bolt 5: end-to-end proof — one commit adds infra test and `pnpm lint` to `pr-build`; the rest
  is verification with no commit: template diff main vs branch, website headless smoke,
  sandbox deploy of main, smoke, in-place update to the branch, smoke again, with a temporary
  Cognito test user deleted afterwards. Results go in the PR description.

## Implementation Reference

> ⚠ **This section applies only after all units are defined, validated, and
> the HANDOFF phase is reached.** Ignore this section during decomposition.

When ready to implement this unit, create three implementation documents:

1. **`requirements.md`** — Full requirements using EARS notation
2. **`design.md`** — Technical design document
3. **`tasks.md`** — Implementation task breakdown with checkpoints

See the handoff reference for detailed instructions on each document.

## Unit Outcome

**Unit:** `aidlc/sprints/dependabot-20261215/units/01-dependency-toolchain-refresh.md`
**Status:** Done
**Shipped:** pnpm 12.29.0 with gitleaks/lefthook, eslint 9 flat config, infra tests on vitest 4, and a regenerated lockfile with two minimatch overrides. `pr-build` now runs the infra test, root lint, and a tracked-diff guard. The main-then-branch sandbox deployment and both authenticated smoke runs passed.
**PR:** See the pull request opened from this branch to `main`.
**Drift from the unit definition:** None. `glob` was absent from the regenerated tree, so its conditional override was not needed.
