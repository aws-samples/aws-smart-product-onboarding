# Implementation Plan: Address Dependabot findings

**Generated:** 2026-12-15
**Complexity:** Lightweight
**Strategy:** Single unit (Strategy D, parallel streams, was considered and dropped)
**Team:** 1 developer; one worker agent builds the unit
**Target unit duration:** hours (agent-built)

---

## Project Summary

Four Dependabot alerts are open on `aws-samples/aws-smart-product-onboarding`, all
development-only npm packages in `pnpm-lock.yaml`: cross-spawn #602 and #605 (high,
Windows-only injection), glob #604 (medium) and minimatch #603 (low). They come in
through jest 29 and eslint 8. Rather than adding more pins to the 32 existing
`pnpm.overrides`, this sprint moves the toolchain forward: pnpm 12.29.0, vitest 4 for
`packages/infra` (root and website already use vitest), eslint 9 with flat config, and
one fresh lockfile with the overrides trimmed to what the new tree still needs. Trial
resolutions on 2026-12-15 showed glob 7 leaves the tree once jest and eslint 8 are
gone, and only the minimatch overrides remain necessary (nx 24, @vue/language-core 2.2
and syncpack 13 pin exact vulnerable versions). It is one unit because every change
edits the root `package.json` and `pnpm-lock.yaml`, and the override trim only means
something against the final tree. Read `elaboration-log.md` in this folder for the
evidence behind each decision.

---

## Unit Catalogue

### Unit 01: Dependency toolchain refresh

**File:** `aidlc/sprints/dependabot-20261215/units/01-dependency-toolchain-refresh.md`
**Branch:** `feature/01-dependency-toolchain-refresh`
**Description:** Close alerts #602–#605 by moving to pnpm 12, vitest 4 in infra and eslint 9, regenerating the lockfile and trimming overrides, with the CI and secret-scan gaps closed and an end-to-end sandbox proof.
**Key deliverables:**

- `.gitleaks.toml` (defaults + AWS account-ID rule + test allowlist), run before every commit through a lefthook `pre-commit` hook (`lefthook.yml`) and in `pr-build`
- `packageManager: pnpm@12.29.0`; overrides and build-script allowlist in `pnpm-workspace.yaml`; CI reads the pnpm version from `packageManager`
- `packages/infra` tests on vitest 4; jest, ts-jest, @types/jest, jest-junit removed
- eslint 9 flat config (`eslint.config.mjs`) in root, infra and website, typescript-eslint 8
- Regenerated `pnpm-lock.yaml`, overrides trimmed with a reason each, `pnpm audit` clean or explained
- End-to-end proof: `pr-build` runs infra test and repo-wide lint; CDK template diff main vs branch explained; website headless smoke; sandbox redeploy of main, smoke, in-place update to the branch, smoke again

**Dependencies:** None — can start immediately
**Suggested assignee:** one worker agent
**Estimated duration:** hours
**Demo checkpoint:** smoke passes on the sandbox stack after the in-place update; `pr-build` green on pnpm 12 with infra tests and repo-wide lint; zero open Dependabot alerts on main after merge (or #604 dismissed with its reason)

---

## Dependency Graph

```
Unit 01 (dependency-toolchain-refresh)   ← no dependencies

Inside the unit, bolts run in order, one commit each:
Bolt 1 gitleaks config + lefthook hook + CI step, then pnpm 12 → Bolt 2 infra vitest → Bolt 3 eslint 9 → Bolt 4 lockfile + override trim + audit
→ Bolt 5 end-to-end proof (CI gaps closed, template diff, website smoke, sandbox deploy main → branch)
```

---

## Execution Order and Assignment

Single unit; no waves. One worker builds Bolts 1–5 in order on one branch. Bolts 1–4
are one commit each, and each passes `pnpm lint` and `pnpm test` locally before the
next starts, so a red CI run can be traced to a commit. Bolt 5 adds one commit (infra
test and `pnpm lint` in `pr-build`), then runs the verification: template diff,
website smoke, sandbox deploy of main and the in-place update with smoke calls on
both. Its results go in the PR description, not in commits.

---

## Branch and Merge Guide

### Branch Naming

| Unit | Suggested Branch |
|------|-----------------|
| 01 — dependency-toolchain-refresh | `feature/01-dependency-toolchain-refresh` |

### Merge Sequence

**Merge 1: Unit 01 → main**

- Who merges: the developer
- Prerequisite: `pr-build` green; PR lists each remaining override with its reason and any remaining `pnpm audit` finding with its reason
- Unblocks: sprint close
- Notes: after merge, read the open Dependabot alerts with `gh api repos/aws-samples/aws-smart-product-onboarding/dependabot/alerts?state=open`. If #604 is still open, dismiss it with the written reason from the unit file. Contributors must re-run `pnpm install` after pulling, since the pnpm version and override location change.

---

### Merge Conflict Hotspots

| File / Area | Touched By | Owner for Conflict Resolution |
|-------------|-----------|-------------------------------|
| `pnpm-lock.yaml` | Unit 01, and any other PR merged to main meanwhile | Unit 01 worker: take main's `package.json` changes, then delete and regenerate the lockfile under pnpm 12; never hand-merge it |
| root `package.json` | Unit 01 | Unit 01 worker |

---

## Risk and Coordination Notes

- **Other PRs during the sprint:** any PR that changes dependencies while Unit 01 is open forces a lockfile regeneration on the Unit 01 branch. Avoid merging dependency changes until it lands.
- **pnpm 12 build-script gate:** install fails, rather than warns, on unapproved build scripts; lefthook's postinstall joins @swc/core, esbuild, nx and unrs-resolver on the allowlist. Prove the allowlist with a clean install from an empty store.
- **`.npmrc` keys under pnpm 12:** confirm each is still read, or move it to `pnpm-workspace.yaml`.
- **Lint fallout:** typescript-eslint 8 defaults may flag existing code. Fix the code, or match the eslint 8 rule setting; do not loosen beyond it.
- **Runtime dependencies move too:** a fresh resolution with `resolution-mode=highest` bumps the website bundle and `aws-cdk-lib` within their ranges. The template diff, website smoke and sandbox deploy are the checks for this.
- **Sandbox account:** the developer's own us-east-1 sandbox, which already runs the stack. The developer gives the account to the build chat at deploy time. Its ID must never appear in a tracked file, commit or PR. The gitleaks default rules do not catch account IDs (probed 2026-12-15), so Bolt 1 adds a repo `.gitleaks.toml` with an account-ID rule; a lefthook `pre-commit` hook runs `gitleaks git --pre-commit --staged` before every commit, and `pr-build` runs gitleaks on the PR. The stack stays up afterwards.
- **`pnpm lint` ran nothing:** the root script targets `eslint`, a target no project defines, so lint passing proved nothing before this unit. Check that the `pnpm lint` output names the root, infra and website targets.
- **Smoke prerequisites:** the website smoke needs the sandbox stack's `runtime-config.json` (copied, not committed). The API smoke uses a temporary Cognito user that is deleted afterwards even if a smoke run fails; its password stays in the build chat's shell.
- **Contributor pnpm versions:** pnpm 11+ ignores `pnpm.overrides` in `package.json`, which is why the overrides move and `packageManager` is pinned.

---

## Definition of Done

Applies to every unit before it can be merged to main:

- [ ] All user stories from the unit file are implemented
- [ ] All NFRs from the unit file are met (with evidence)
- [ ] Unit tests written and passing
- [ ] Code reviewed by at least one other developer
- [ ] No regressions in dependent units
- [ ] Branch rebased on latest main before merge
- [ ] Demo checkpoint verified
- [ ] Outcome recorded in the unit's PR — before merging this unit, run unit-completion
- [ ] Each remaining override and each remaining `pnpm audit` finding is listed with its reason in the PR
