# Sprint Planning — Mob Elaboration Log

## Intent

Address dependabot findings

## Understanding

Resolve the open Dependabot alerts on `aws-samples/aws-smart-product-onboarding`
(read live with `gh api .../dependabot/alerts?state=open` on 2026-12-15, main at
`e5be4bd`, in sync with origin). There are four open alerts, all in the npm
ecosystem, all in `pnpm-lock.yaml`, all development scope (none ship in a Lambda
bundle or the website build):

| Alert | Package | Severity | Locked | Vulnerable range | First patched | Pulled in by |
|-------|---------|----------|--------|------------------|---------------|--------------|
| #605 | cross-spawn | high (CVSS 8.1) | 7.0.6 | >=7.0.0 <7.1.1 | 7.1.1 | eslint 8.57.1, execa 5 (jest-changed-files) |
| #602 | cross-spawn | high (CVSS 0) | 7.0.6 | >=7.0.4 <7.1.0 | 7.1.0 | same |
| #604 | glob | medium (CVSS 0) | 7.2.3 | <=14.0.5 | 14.0.6 | jest 29.7 (@jest/reporters, jest-config, jest-runtime), rimraf 3 (flat-cache, eslint 8), test-exclude 6 |
| #603 | minimatch | low (CVSS 3.7) | 11.0.8 | >=11.0.6 <=11.0.9 | 11.0.10 | eslint/typescript-eslint tooling |

Both cross-spawn advisories are Windows-only command/argument injection.

Existing convention: earlier findings were fixed with root `package.json`
`pnpm.overrides` range pins (e.g. `minimatch@>=10.0.0: ">=11.0.1 <12.0.0"`,
`picomatch`, `flatted`, `axios`). There is no `.github/dependabot.yml`, and no
Dependabot PRs are open, so alerts come from GitHub's default dependency graph
scanning. No Python (uv) alerts are open.

Evidence about effort:

- cross-spawn and minimatch fix within their current major (7.x, 11.x): an
  override floor bump plus a lockfile refresh.
- glob is the hard one: the only patched version is 14.0.6, while jest 29 and
  rimraf 3 depend on glob 7's API. Jest 30 still uses glob 10, so upgrading jest
  does not clear it either. Forcing glob 7 → 14 through an override would likely
  break jest. The real choices are an override that is proven by the test suite,
  removing the dependents, or dismissing the alert with a written reason.
- cross-spawn and much of minimatch/glob come through eslint 8.57.1, which is
  end of life. Moving to eslint 9 would clear part of the tree but is a larger
  change (flat config across three packages) that the intent did not ask for.

## Phase: INIT

**Confirmed:** User confirmed the understanding as written (npm dev-only alerts #602-#605; Python not in scope).

## Assessment

| Factor | Rating | Rationale |
|--------|--------|-----------|
| Scope | Lightweight | Root `package.json` overrides and `pnpm-lock.yaml`; possibly lint config if eslint moves |
| Users | Lightweight | Maintainers and contributors only; nothing user-facing changes |
| Integrations | Lightweight | GitHub Dependabot alerts only |
| Data | Lightweight | No data |
| Risk | Standard | Dev-only, but a forced glob major can break jest across packages |
| Clarity | Standard | Fix path is clear for three alerts; glob and the eslint question are open |

**Overall:** Lightweight

**Recommended depth:** 4 questions (glob disposition, eslint 9, dependabot.yml, proof of done)

## Phase: ASSESS

**Confirmed depth:** Lightweight (4 questions).

## Question 1: glob alert disposition

[Scope] Decision. The only patched glob is 14.0.6; locked glob 7.2.3 is used by jest 29 and rimraf 3, which expect glob 7's API. Options: (a) override glob to >=14.0.6 and let the test suite prove or break it; (b) remove or replace the dependents (not possible for jest 29 without a major jest change); (c) dismiss alert #604 on GitHub with a written reason (dev-only, needs absolute ignore pattern plus braces in the root path, not reachable from our usage), and fix only the other three.

## Phase: QUESTIONING (1)

**Answer:** Try the glob override (pin glob >=14.0.6), prove it with lint and tests across packages, fall back to dismissing #604 with a written reason if it breaks. User also asked the risk of leaving glob 7 and whether moving jest to vitest adds value.

Findings given in reply (2026-12-15):
- jest is used only in `packages/infra` (6 test files under `test/`, no `jest.*` calls, no snapshot files, ts-jest transform, jest-junit reporter writing `test-reports/`, which no workflow reads). Root and website already run vitest 4.
- glob 7.2.3 has two roots: jest 29 (@jest/reporters, jest-config, jest-runtime, test-exclude via babel-plugin-istanbul) and eslint 8 (file-entry-cache 6 -> flat-cache 3 -> rimraf 3).
- Moving infra to vitest removes the jest root and the execa path to cross-spawn; glob 7 stays via eslint 8 until eslint moves to 9.

## Question 2: infra test runner

[Scope] Decision. Move `packages/infra` tests from jest 29 to vitest 4 in this sprint, or keep jest and rely on the glob override?

## Phase: QUESTIONING (2)

**Answer:** Yes, move `packages/infra` tests from jest 29 to vitest 4.

## Question 3: eslint 8 to 9

[Scope] Decision. eslint 8.57.1 (end of life) is the remaining parent of glob 7 (file-entry-cache 6 -> flat-cache 3 -> rimraf 3) and of minimatch 3. Three `.eslintrc.json` files (root 77, infra 125, website 128 lines) use @typescript-eslint 7, eslint-plugin-import, eslint-plugin-prettier, eslint-config-prettier and eslint-import-resolver-typescript. Moving to eslint 9 means flat config (`eslint.config.mjs`) in three places and typescript-eslint 8. Options: (a) move to eslint 9 in this sprint, no glob override needed; (b) stay on eslint 8 and pin glob >=14.0.6 under rimraf 3, falling back to dismissing #604.

## Phase: QUESTIONING (3)

**Answer:** Yes, move eslint 8 to 9 (flat config, typescript-eslint 8) in this sprint. With jest and eslint 8 gone, glob 7 leaves the tree, so the glob override from Q1 is expected to be unnecessary; Q1's fallback (dismiss #604 with a reason) still applies if anything still pulls glob <=14.0.5.

**Correction to Understanding:** Dependabot security updates are enabled on the repo (`automated-security-fixes`: enabled, not paused) and it has opened and merged PRs before (#115, #96, #59). The INIT note that "Dependabot never opens fix PRs" was wrong. No PR is open for #602-#605, likely because each fix is transitive behind a major bump or needs an override. A `.github/dependabot.yml` would add scheduled version updates and grouping, not security PRs. The repo has two uv lockfiles (`packages/smart-product-onboarding/uv.lock`, `notebooks/uv.lock`) and the most recent fixed alerts were nltk.

## Question 4: dependabot.yml

[Scope] Decision. Add `.github/dependabot.yml` with scheduled, grouped version updates (npm root, uv workspace, notebooks, GitHub Actions), or leave configuration as is.

## Phase: QUESTIONING (4)

**Answer:** No. Leave `.github/dependabot.yml` out of this sprint. The user noted that Dependabot's merged PRs were routine bumps within existing ranges, and that scheduled updates would not have helped with major-version moves like eslint 9 and vitest. Agreed in part: Dependabot version updates do open major-version PRs by default, but those PRs are one per package and often conflict with the root `pnpm.overrides` and peer ranges, so they stall. That is the reason this sprint does the majors by hand. Decision: out of scope.

## Phase: READY_CHECK

Decisions so far: (1) glob override first, dismiss #604 with a reason if it breaks; (2) infra tests move from jest to vitest; (3) eslint 8 moves to 9 with flat config; (4) no dependabot.yml. cross-spawn (#602, #605) and minimatch (#603) are fixed by raising their override floors; that follows from the intent and Q1 and needed no separate question.

**Answer:** Not yet. The user asked whether these changes let us remove any pnpm overrides.

## Question 5: override pruning and lockfile regeneration

[Scope] Decision. Evidence gathered 2026-12-15 in scratch worktrees of `origin/main` (`e5be4bd`), resolved with pnpm 9.15.9 (the CI version) `install --lockfile-only`, then `pnpm audit --json`:

| Tree | Open audit findings |
|------|---------------------|
| main as is (32 override entries) | cross-spawn 7.0.6 (critical/high), effect 3.21.0 (high, `<=3.22.0`), glob 7.2.3 (moderate), minimatch 11.0.8 (low) |
| main, overrides removed, lockfile reused | ajv, cross-spawn, effect, glob, lodash, minimatch (23 findings) |
| main, overrides removed, lockfile regenerated | glob 7.2.3, minimatch 9.0.5 / 9.0.9 / 10.2.5 |
| vitest + eslint 9, overrides removed, lockfile regenerated | minimatch 9.0.5 / 9.0.9 / 10.2.5 only; glob gone |

Findings:
- The upgrades remove glob, which never had an override. They do not by themselves free any override; regenerating the lockfile does. Every non-minimatch override is satisfied by upstream ranges on today's registry (cross-spawn 7.1.2, effect 3.22.6, lodash 4.18.1, ajv 8.20.0 / 6.15.0, uuid 11.1.1 only).
- minimatch overrides stay: nx 24.0.6 and @nx/devkit pin `minimatch: 10.2.5`, @vue/language-core 2.2.0 pins 9.0.9, syncpack 13.0.4 pins 9.0.5.
- `effect` 3.21.0 on main is flagged high by `pnpm audit` (`<=3.22.0`) but has no Dependabot alert; the current override floor `>=3.20.0` is stale. Via syncpack.
- Local pnpm is 11.23.0, which ignores the `pnpm` field in `package.json` ("The \"pnpm\" field in package.json is no longer read by pnpm ... pnpm.overrides"). CI pins pnpm 9 (`pnpm/action-setup@v4`, `version: '9'`) and there is no `packageManager` field, so a contributor on pnpm 11 silently drops every override on install. Not in scope yet; raised as a later question.

Options: (a) regenerate the lockfile and prune overrides down to minimatch (plus any the regenerated tree still needs); (b) keep the overrides and only raise the floors that are stale (cross-spawn, minimatch, effect).

## Phase: QUESTIONING (5)

**Answer:** Regenerate `pnpm-lock.yaml` and trim `pnpm.overrides` to the entries the regenerated tree still needs (expected: minimatch, because nx 24, @vue/language-core 2.2 and syncpack 13 pin exact vulnerable versions). Each remaining override gets a one-line reason in the PR. This also clears the effect 3.21.0 finding. The Q1 glob override is superseded: glob leaves the tree with vitest + eslint 9.

## Question 6: pnpm version pin

[Scope] Decision. Local pnpm 11.23.0 ignores `pnpm.overrides` in `package.json`; CI pins pnpm 9. Probe 2026-12-15 in scratch: a `package.json` with `"packageManager": "pnpm@9.15.9"` makes pnpm 11 run 9.15.9 (`pnpm --version` printed 9.15.9). Options: (a) add `"packageManager": "pnpm@9.15.9"` to the root `package.json` so every contributor and CI resolve with the same pnpm and the overrides are honoured; (b) move to pnpm 10/11 (overrides into `pnpm-workspace.yaml`, CI version bump, review the default block on dependency build scripts for esbuild, @swc/core and nx); (c) leave it out.

## Phase: QUESTIONING (6)

**Answer:** Move to the latest pnpm. npm `dist-tags.latest` on 2026-12-15 is pnpm 12.29.0 (local is 11.23.0, CI pins 9).

Probe 2026-12-15 in a scratch worktree of `origin/main` with `pnpm dlx pnpm@12.29.0 install`, overrides moved from `package.json` `pnpm.overrides` into `pnpm-workspace.yaml` `overrides:`:
- The overrides in `pnpm-workspace.yaml` were honoured (written to the lockfile `overrides:` block). Lockfile stays `lockfileVersion: '9.0'`.
- Install exits 1 with `ERR_PNPM_IGNORED_BUILDS`: "Ignored build scripts: @swc/core@1.5.29, esbuild@0.28.2, nx@24.0.6, unrs-resolver@1.11.1". pnpm 12 fails, not warns, so each must be allowed explicitly in `pnpm-workspace.yaml` or CI breaks. The root `postinstall` (uv sync of the Python workspace) ran.
- `.npmrc` (`resolution-mode=highest`, `prefer-workspace-packages`, `link-workspace-packages`, `yes`) produced no warning; whether pnpm 12 still reads each from `.npmrc` must be checked during the build and moved to `pnpm-workspace.yaml` if not.

Scope consequence: root `package.json` gains `"packageManager": "pnpm@12.29.0"` and loses the `pnpm` field; `pnpm-workspace.yaml` carries the trimmed overrides and the build allowlist; `pr-build.yml` reads the pnpm version from `packageManager` (drop `version: '9'`); README install line updated (line 91 currently `npm install -g pnpm@^8.15.9 aws-cdk`). This replaces the pin-pnpm-9 option.

## Phase: READY_CHECK

**Answer:** Yes, proceed to team structure.

## Team Topology Question: Team size and structure

Who builds these units: one developer (or one agent build chat working unit by unit), or several people or agent workers in parallel? Every piece of work in this sprint edits the root `package.json` and `pnpm-lock.yaml`, so parallel units would collide on the lockfile.

## Phase: TEAM_TOPOLOGY

**Answer:** One developer with many worker agents in parallel.

## Team Topology (proposed, superseded)

**Team structure:** 1 developer driving parallel agent workers (conductor build chat)
**Unit delivery expectation:** each unit is one PR to main with a green `pr-build`; no demo slices (tooling-only sprint)
**Parallel work:** foundation first, then two parallel streams
**Target unit duration:** hours per unit (agent-built)
**Integration approach:** `pnpm-lock.yaml` and root `package.json` are shared by every unit. The foundation unit owns the pnpm move, lockfile regeneration and override trim, so the parallel units start from a clean, trimmed tree. Parallel units do not hand-merge the lockfile: the second to merge takes main's lockfile and re-runs `pnpm install` to regenerate it.
**Risk areas:** typescript-eslint 8 defaults may flag existing code; pnpm 12 `.npmrc` settings may no longer be read; build-script allowlist must be complete or CI install fails.
**Selected strategy:** D (Parallel Streams)
**Decomposition notes:** 01 foundation (pnpm 12 + lockfile regeneration + override trim, cross-spawn/minimatch/effect fixed); 02a infra jest -> vitest; 02b eslint 8 -> 9 (root, infra, website). No separate sync unit: each stream keeps `pnpm audit` and the override list correct for its own change, and the sprint-level done check (zero open alerts, #604 closed or dismissed with reason) runs after both streams merge.

**User challenge:** Why not one big unit? Many version changes, but testing and fixing what breaks is the same work either way.

**Assessment:** Agreed. The parallel gain is small (02a is 6 test files and one config; 02b is 3 lint configs) and the split costs a lockfile regeneration per stream plus a rebase-and-regenerate for whichever merges second, and the override list has to be re-checked after each. One unit regenerates the lockfile and trims overrides once, against the final tree. Cost of one unit: a larger PR, and a red CI run does not say which change broke it. Mitigation: one commit per concern in a fixed order (pnpm 12, vitest, eslint 9, lockfile regeneration and override trim), each passing lint and tests locally before the next.

## Team Topology

**Team structure:** 1 developer; one worker agent builds the unit
**Unit delivery expectation:** one PR to main with a green `pr-build`
**Parallel work:** none; the work is sequential inside one unit
**Target unit duration:** hours (agent-built)
**Integration approach:** single branch; lockfile regenerated once at the end against the final dependency set
**Risk areas:** typescript-eslint 8 defaults may flag existing code; pnpm 12 `.npmrc` reading; build-script allowlist completeness
**Selected strategy:** single unit (fewer, larger units; Strategy D dropped)
**Decomposition notes:** one commit per concern, in order: pnpm 12 move, infra vitest, eslint 9, lockfile regeneration + override trim + audit. Sprint done check (zero open alerts, #604 closed or dismissed with reason) is the unit's last acceptance criterion.

**Confirmed:** User chose the single unit and asked to generate it and the plan.

## Phase: DECOMPOSE

## Decomposition Summary

One unit, `units/01-dependency-toolchain-refresh.md`, with four bolts in order (pnpm 12; infra jest to vitest; eslint 9; lockfile regeneration, override trim and audit). Every log answer maps to it: Q1 glob fallback (story 6), Q2 vitest (story 3), Q3 eslint 9 (story 4), Q4 no dependabot.yml (not built; recorded in Decisions), Q5 lockfile and trim (story 5, NFR audit), Q6 pnpm 12 (stories 1-2), topology single unit (rationale, plan).

## Plan Generated

`aidlc/sprints/dependabot-20261215/plan.md` written. 1 unit, 1 merge sequence, single-unit strategy (Strategy D considered and dropped).

## Question 7: end-to-end testing (raised at DECOMPOSE review)

User asked what end-to-end testing makes sense. Findings 2026-12-15 from `.github/workflows/pr-build.yml` and `project.json` files:
- `pr-build` runs install, the three generated-type drift checks, the website `build` target (which depends on website `lint`, `compile`, `bundle`, `test`), and infra `synth` (which depends on infra `compile` and the Python package builds). It does not run the infra `test` target (jest today, vitest after this unit), infra `lint`, or root lint. So "pr-build green" proves nothing about Bolts 2 and 3 in infra or root.
- The regenerated lockfile is not dev-only: with `resolution-mode=highest` a fresh resolution moves runtime dependencies to the newest version in range, including the website bundle (React, Amplify, TanStack) and `aws-cdk-lib`, which shapes the synthesized CloudFormation. Lambda code is Python (`Code.fromAsset`) and Docker images, so JS changes do not reach Lambda assets.

Options offered: (1) add infra test and repo-wide lint to `pr-build`; (2) synth on main and on the branch and diff the templates with asset hashes normalised; (3) headless browser smoke of the built website under `vite preview` (sign-in page renders, no console errors); (4) deploy to a sandbox account with smoke calls, only if (2) shows changes beyond asset hashes.

## Phase: QUESTIONING (7)

**Answer:** All four checks, and always deploy. Added to the unit as stories 7-10: CI runs infra test and repo-wide lint; template diff main vs branch; website headless smoke under `vite preview`; sandbox deploy of main, smoke, in-place update to the branch, smoke again (tests the upgrade path a real deployer takes).

## Question 8: sandbox account

[Integration] Constraint. Which AWS account and region does the sandbox deploy use, and what happens to the stack afterwards? The deploy needs Docker, Bedrock model access for the cross-region inference profiles, and CDK bootstrap in that account and region.

## Phase: QUESTIONING (8)

**Answer:** The developer's own sandbox account in us-east-1, which already has the stack deployed. The account ID must never be committed to the repo, so it is not written in this folder; the developer supplies it to the build chat at deploy time. The stack stays up after the run (it is the developer's standing sandbox); no teardown in this unit.

Consequences for the unit: the deploy starts by redeploying main over the existing stack so the baseline is known, then updates in place to the branch. A guard checks that no 12-digit number that could be an AWS account ID appears in the PR diff.

## Phase: QUESTIONING (8)

**Correction (user):** gitleaks already prevents account IDs leaking and should run before each commit; replace the 12-digit diff guard with it.

Probe 2026-12-15 (scratch, gitleaks 8.30.1 from mise on PATH): the repo has no `.gitleaks.toml`, no pre-commit hook (`.git/hooks/pre-commit` absent, no `core.hooksPath`), and no CI step. With the default ruleset, a file holding a 12-digit account ID as `account: "..."` and `aws_account_id = ...` returned "no leaks found". So on this host the default rules do not catch account IDs. A custom rule extending the defaults (`aws-account-id`: ARN account field, or a 12-digit value after an `account`/`account_id`/`aws_account` key) caught both forms and an ARN, and ignored a 12-digit version number. Run over the current tree, that config reports 16 findings outside node_modules: 10 `aws-account-id` hits in Python test fixtures using placeholders (000000000000, 000000000001, 111111111111, 555555555555), and 6 default-rule hits on fake secrets in test files (aws-access-token, generic-api-key, jwt). These need an allowlist before gitleaks can gate commits.

## Question 9: gitleaks in the repo

[Risks] Decision. Should the unit add a repo `.gitleaks.toml` (defaults plus the account-ID rule, allowlist for placeholder IDs and test fakes) and run gitleaks before each commit; and should it also run in `pr-build`, so a commit made without the local step is still caught?

## Phase: QUESTIONING (9)

**Answer:** Run gitleaks before each commit and in `pr-build`. The unit adds `.gitleaks.toml` (defaults + account-ID rule + allowlist for test placeholders and fakes), the worker runs `gitleaks git --pre-commit --staged` before every commit, and `pr-build` runs gitleaks over the PR's commits. This replaces the 12-digit diff guard from Q8.

**Steer (user):** add a hook manager, so the before-commit gitleaks run is shared through the repo rather than living only in an untracked `.git/hooks` file.

## Question 10: which hook manager

[Scope] Decision. npm registry 2026-12-15: husky 9.1.7 (no postinstall; installed by a root `prepare` script, hooks are shell files in `.husky/`); lefthook 2.3.3 (npm package with `postinstall: node postinstall.js`, which pnpm 12 blocks unless allowlisted; hooks in one `lefthook.yml`; language-neutral, also on this host via mise). pre-commit (Python framework) has an upstream gitleaks hook but needs a separate `pre-commit install` per clone and its own toolchain. Both npm options call the gitleaks binary on PATH, so a contributor without gitleaks needs a clear failure message. The hook runs gitleaks only; nothing else was asked for.

## Phase: QUESTIONING (10)

**Answer:** lefthook. Root dev dependency `lefthook` (2.3.3 on 2026-12-15), `lefthook.yml` with a `pre-commit` hook running `gitleaks git --pre-commit --staged` with the repo config, lefthook's postinstall added to the pnpm 12 build allowlist, and a clear failure when gitleaks is not on PATH. Committed in Bolt 1 with `.gitleaks.toml` so every later commit is scanned.

## Phase: DECOMPOSE

Unit 01 and `plan.md` updated for Q7-Q10.

## Phase: VALIDATE

## Validation Report (2026-12-15)

| Check | Status | Issues |
|-------|--------|--------|
| Decision Coverage | ⚠ | 1 |
| Dependency Ordering | ✅ | 0 |
| Functionality Gaps | ⚠ | 3 |
| Bounded Context Integrity | ✅ | 0 |
| NFR Completeness | ✅ | 0 |
| Plan Consistency | ⚠ | 2 |

Findings:
- Log Q4: "no `.github/dependabot.yml`" is not referenced by the unit; a builder could add one. Add an Out of scope line.
- Unit 01: root `pnpm lint` runs `nx run-many --target=eslint`, and no project defines an `eslint` target (infra has `lint`; website has `lint`, `lint:fix`; the root package has no `project.json`). So `pnpm lint` lints nothing today, the NFR "`pnpm lint` passes" is vacuous, and the root `.eslintrc.json` is never exercised. The unit must make root `lint` run every package's lint target, including the root's.
- Unit 01: the API uses a Cognito user pool authorizer on every operation (`open-api-rest-api.ts`), so the sandbox smoke call needs a signed-in test user; the unit does not say where that user and its password come from.
- Unit 01: the website validates `runtime-config.json` on load (`src/config/runtime.tsx`), so the `vite preview` smoke needs the sandbox stack's runtime config (from the stack's configuration bucket) or it shows the config error instead of the sign-in page.
- Unit 01: Description says "nothing in a Lambda bundle or the website build changes behaviour"; Q7 found the regenerated lockfile moves the website's runtime dependencies and `aws-cdk-lib`. The description also omits gitleaks, lefthook and the CI changes.
- plan.md: Execution Order says "Bolts 1–4"; the unit has five bolts, and Bolt 5's deploy cannot be "one commit that passes lint and tests locally".

## Phase: VALIDATE

**Answer:** Apply the fixes; temporary Cognito test user for the smoke.

Applied 2026-12-15: Out of scope line (dependabot.yml, Python deps, Python lint); description rewritten (runtime deps move, CI and secret-scan gaps, end-to-end proof); new story for root `pnpm lint` running every package's `lint` target including a new root target, and the NFR now requires the output to show each target ran; website smoke copies the stack's `runtime-config.json` uncommitted; new story for a temporary Cognito user (generated password in the build chat's shell only, deleted after both smoke runs even on failure); Bolt 3 and Bolt 5 updated; plan Execution Order covers Bolts 1-5 with Bolt 5 as one commit plus verification recorded in the PR.

## Re-validation

| Check | Status | Issues |
|-------|--------|--------|
| Decision Coverage | ✅ | 0 |
| Dependency Ordering | ✅ | 0 |
| Functionality Gaps | ✅ | 0 |
| Bounded Context Integrity | ✅ | 0 |
| NFR Completeness | ✅ | 0 |
| Plan Consistency | ✅ | 0 |

## Phase: VALIDATE

**Answer:** Continue to handoff.

## Phase: HANDOFF

Gate check: unit file present (`units/01-dependency-toolchain-refresh.md`), plan present (`plan.md`), VALIDATE re-run with no issues, user accepted. No `specs/` folder created: the sprint-builder app writes each unit's specs itself. Roadmap presented and session stopped as the user asked.
