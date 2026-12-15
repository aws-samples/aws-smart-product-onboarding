# Design: Dependency toolchain refresh

Requirements: `requirements.md` in this folder. Unit:
`/local/home/strunkjd/workplace/aws-smart-product-onboarding-wt-dependabot-20261215-01-dependency-toolchain-refresh/aidlc/sprints/dependabot-20261215/units/01-dependency-toolchain-refresh.md`.

## Overview

The unit is five steps on one branch, `feat/dependabot-20261215-01-dependency-toolchain-refresh`,
in a fixed order. Steps 1-4 change tooling and dependencies, one commit each. Step 5 adds one CI
commit and then runs the end-to-end proof, whose results go in the PR description. Every commit
carries its own lockfile update and is proven in a clean checkout, and the from-scratch lockfile
regeneration happens once, in step 4.

```mermaid
flowchart LR
  B1["1. gitleaks + lefthook + CI scan,<br/>then pnpm 12"] --> B2["2. infra jest to vitest"]
  B2 --> B3["3. eslint 9 flat config,<br/>root lint target"]
  B3 --> B4["4. lockfile from scratch,<br/>override trim, audit"]
  B4 --> B5["5. CI runs infra test + lint<br/>(commit), then template diff,<br/>website smoke, sandbox deploy"]
  B5 --> PR["PR: unit-completion, pr-build green"]
  PR --> M["after merge: live alert read"]
```

Each commit in steps 1-5 goes through the same gate before the next step starts (requirement
11.3): `git worktree add --detach "$KIROCREW_SCRATCH/verify-<n>" <commit>`, then
`pnpm install --frozen-lockfile`, `pnpm test` and the lint check in that tree, then
`git diff --exit-code` (the infra `test` target runs `eslint --fix`, so a fixable violation shows
up as a tracked change rather than a failure), then `git worktree remove`. The working tree's own
`node_modules` never counts as evidence.

Nx commands in this design, in the new `pr-build` steps and in the tasks use the repository's
`pnpm exec nx ... --output-style=stream` form. The existing `npx nx` steps in `pr-build.yml` are
left as they are; changing them is outside this unit.

## Design-time measurements

Read on 2026-12-15 to settle the design. They extend the Measurements in `requirements.md`.

| What | Found | Consequence |
|------|-------|-------------|
| pnpm 12 config sources ([pnpm.io/settings](https://pnpm.io/settings)) | "Only auth, registry, TLS, proxy, and local-address settings are read from .npmrc files. All other settings are configured in pnpm-workspace.yaml" | All four `.npmrc` keys are ignored by pnpm 12. Requirement 2.6 is settled: see D2 |
| pnpm 12 build approval ([pnpm.io/settings/build](https://pnpm.io/settings/build)) | `allowBuilds` map (package matcher to `true`/`false`); `strictDepBuilds` defaults to `true` and fails install on an unreviewed build; install writes placeholder entries for unlisted packages into `pnpm-workspace.yaml` | Allowlist is `allowBuilds`, and a placeholder written by install must never be committed as-is |
| Root ESLint scope | `.eslintrc.json` ignores `packages/**/*.*`, and `git ls-files` shows no `.ts`, `.tsx`, `.js` or `.mjs` file at the root outside `packages/` | The root `lint` target (requirement 5.1) lints only the root's own `eslint.config.mjs`. See D7 |
| ESLint `extends` in all three configs | only `plugin:import/typescript` and `plugin:prettier/recommended`; no `eslint:recommended`, no typescript-eslint recommended set | typescript-eslint 8's recommended defaults do not apply unless a config adds them. The flat configs add none (requirement 4.2) |
| Rule order in the old configs | the `rules` block is applied after `plugin:prettier/recommended`, so `key-spacing`, `no-multiple-empty-lines` and `no-trailing-spaces` are on even though eslint-config-prettier turns them off | The flat config must put the prettier config before the rules object, or those three rules silently turn off |
| Infra type checking in tests | `ts-jest` type-checks each test file against `tsconfig.dev.json`; vitest transpiles without type checking; `tsconfig.json` (used by `compile`) includes only `src/**/*.ts` | Without a new check, the infra test files lose type checking. See D4 |
| Infra `tsconfig.dev.json` `types` | unset, so every `@types/*` package is visible, including `@types/jest` | Removing `@types/jest` needs `vitest/globals` added to `types` (with `node`) |
| Website hosting | `SmartproductonboardingdemowebsiteProps` writes `runtime-config.json` to the configuration bucket under `frontend/`; the website is not hosted by the stack (`websiteUrl` is "See packages/website/README.md") | Both website smokes run the built site locally under `vite preview` with the sandbox's runtime config |
| Cognito web client | `authFlows: { userPassword: true, userSrp: true }` | The API smoke can get an ID token with `aws cognito-idp initiate-auth --auth-flow USER_PASSWORD_AUTH` |
| API shape for the smoke | `uploadFile` returns a presigned URL and `objectKey`; `generateProduct` takes `productImages` (S3 keys) and `metadata` | The product smoke is: upload each image of one `samples/` item, then call `generateProduct` |
| CDK env | `main.ts` takes `account` and `region` from `CDK_DEFAULT_ACCOUNT` and `CDK_DEFAULT_REGION` | Synth for the template diff runs with no AWS credentials, so the templates hold no account ID |

## Components and decisions

### Step 1: secret scanning, then pnpm 12 (requirements 1, 2)

**`.gitleaks.toml` (repo root).**

```toml
[extend]
useDefault = true

[[rules]]
id = "aws-account-id"
description = "AWS account ID in an ARN or after an account key"
regex = '''(?i)(?:arn:aws[a-z-]*:[a-z0-9-]*:[a-z0-9-]*:(\d{12}):|\b(?:aws_account(?:_id)?|account(?:_id)?)\b["']?\s*[:=]\s*["']?(\d{12})\b)'''
keywords = ["arn:aws", "account"]

[[rules.allowlists]]
description = "Test placeholder and AWS documentation example IDs"
regexTarget = "secret"
regexes = ['''^(000000000000|000000000001|111111111111|555555555555|123456789012)$''']
```

The rule was probed with gitleaks 8.30.1 against the tree and history (Measurements). It is
anchored to the key or ARN form, so a 12-digit version number elsewhere does not match. The
positive control has one line per form: ARN, `account`, `account_id`, `aws_account` and
`aws_account_id`, so each branch of the key alternation is tested on its own. The five
current fake secrets and the one in history get one `[[allowlists]]` entry each, keyed by
`paths` plus `regexes` on that fake's value (or `stopwords` when the value is generated), never
`paths` alone. The exact list comes from the two baseline scans in requirement 1.2 and goes in
the PR description. The positive-control fixture for requirement 1.3 lives in
`$KIROCREW_SCRATCH`, so it never enters the repository or the hook's staged set.

**lefthook.** Root dev dependency `lefthook` (2.3.x). `lefthook.yml`:

```yaml
pre-commit:
  commands:
    gitleaks:
      run: >-
        command -v gitleaks >/dev/null 2>&1 ||
        { echo "gitleaks is not installed. Install it (https://github.com/gitleaks/gitleaks#installing,
        or 'brew install gitleaks' / 'mise use -g gitleaks') and commit again."; exit 1; };
        gitleaks git --pre-commit --staged --config .gitleaks.toml --redact --no-banner
```

lefthook's npm postinstall runs `lefthook install`, which writes `.git/hooks/pre-commit`
(requirement 1.5). It needs `lefthook: true` in `allowBuilds`. The postinstall skips when
`CI=true`, which is what CI wants. The fresh-clone proof (requirement 1.8) runs after the step 1
commit, in `$KIROCREW_SCRATCH/hook-proof`: clone the local branch, check that `pnpm --version`
prints 12.29.0 (the local pnpm 11 switches to the `packageManager` version; the planning probe
saw it do so for 9.15.9), `pnpm install`, check that
`.git/hooks/pre-commit` exists and names lefthook, stage a file holding a non-placeholder ID in
`account_id = ...` form (expect the commit to fail), then run `git commit` with a `PATH` that has
no gitleaks (expect the install message and a failure). Remove the clone afterwards.

**`pr-build` gitleaks step.** A new first job step after checkout:

- `actions/checkout@v4` with `fetch-depth: 0`. Full history is the simplest way to guarantee the
  base commit is present. The repository is small, so the extra fetch costs seconds.
- Install gitleaks 8.30.1 from its GitHub release tarball (`gitleaks_8.30.1_linux_arm64.tar.gz`,
  since the runner is `ubuntu-24.04-arm`), checked against the release's published SHA-256,
  which is pinned in the workflow. `gitleaks/gitleaks-action` is not used because it needs a paid
  license key for repositories owned by an organization.
- Range guard (requirement 1.10): `BASE=${{ github.event.pull_request.base.sha }}`,
  `HEAD=${{ github.event.pull_request.head.sha }}`; fail if `git cat-file -e "$BASE^{commit}"`
  fails, or if `git rev-list --count "$BASE..$HEAD"` differs from
  `${{ github.event.pull_request.commits }}`. `HEAD` is the PR head, not the merge commit that
  checkout leaves at `HEAD`.
- Scan: `gitleaks git --log-opts="$BASE..$HEAD" --config .gitleaks.toml --redact --no-banner`.

**One commit for step 1 (requirements 1.11, 11.1).** The gitleaks files and the pnpm 12 change
are made together and committed once. Before committing, `pnpm install` under pnpm 12 installs
lefthook and its hook in the working tree, so the hook scans the step 1 commit itself. This keeps
one commit per step and avoids a separate install under pnpm 9 or 11 for a gitleaks-only commit.

**pnpm 12.**

- Root `package.json`: add `"packageManager": "pnpm@12.29.0"`, remove the `pnpm` field.
- `pnpm-workspace.yaml` gains `overrides:` (all 32 entries moved verbatim; step 4 trims them),
  `allowBuilds:` (D1), and the settings moved from `.npmrc` (D2).
- `pr-build.yml`: drop `with: version: '9'` from `pnpm/action-setup@v4`, which then reads
  `packageManager`.
- README: line 88 becomes `pnpm 12 (the version in package.json packageManager)`, and line 91
  drops `pnpm@^8.15.9`, adding `corepack enable` (or `npm install -g pnpm@12.29.0`) on its own line.
- Proof (requirement 2.4): in a clean worktree with `--store-dir "$KIROCREW_SCRATCH/empty-store"`,
  `pnpm install` exits 0 and prints no `ERR_PNPM_IGNORED_BUILDS`, and `git diff` shows that the
  install did not add placeholder entries to `pnpm-workspace.yaml`.

**D1. Build allowlist.** `allowBuilds` lists `@swc/core`, `esbuild`, `nx`, `unrs-resolver` and
`lefthook` as `true`, by name and not by version, so a patch bump does not break install. Any
other package the empty-store install reports gets an explicit `true` (when the package needs its
build to work, for example a native binary) or `false` (when it does not), with a reason in the PR.

**D2. `.npmrc` keys.** pnpm 12 reads none of them, so they move to `pnpm-workspace.yaml` as
`resolutionMode: highest`, `preferWorkspacePackages: true` and `linkWorkspacePackages: true`.
`yes=true` is an npm setting (it auto-confirms `npx`), so it is dropped, with a note in the PR. The
`.npmrc` file is then deleted. pnpm 12 would read it only for auth, and it holds no auth. Before
deleting it, the build confirms with `pnpm config get resolutionMode` that the setting is read
from `pnpm-workspace.yaml`.

### Step 2: infra jest to vitest (requirement 3)

- `packages/infra/vitest.config.mts`:
  `defineConfig({ test: { globals: true, environment: "node", include: ["test/**/*.test.ts", "src/**/__tests__/**/*.ts"], clearMocks: true } })`.
  The include matches jest's `testMatch`. `globals: true` keeps the unimported `describe`, `test`
  and `expect` working (requirement 3.2), so no test file changes.
- `packages/infra/tsconfig.dev.json`: `"types": ["node", "vitest/globals"]`.
- Infra `test` target commands, run in order with `parallel: false`:
  1. `tsc --noEmit -p tsconfig.dev.json`, which replaces the type checking ts-jest did (D4).
  2. `vitest run`. vitest exits 1 when it finds no test files, which meets requirement 3.6. No
     `--passWithNoTests`.
  3. The existing `eslint ... --fix src test` command, updated for eslint 9 in step 3.
- `test:watch`: `vitest`. Checked by starting it under `timeout 60` and confirming the output
  contains vitest's watch prompt (`Waiting for file changes`) before the timeout ends it.
- Infra `devDependencies`: remove `jest`, `ts-jest`, `@types/jest` and `jest-junit`, and add
  `vitest` in the root's range (`^4.1.12`) so syncpack stays aligned. Delete
  `packages/infra/jest.config.js`. The infra `.gitignore` and `.npmignore` entries for
  `coverage` and `test-reports` stay, so old local output remains ignored.
- Parity (requirement 3.1): before the change, run jest on main in a clean worktree and record
  the file count and test count. After the change, vitest must report 6 files and the same test
  count.

**D3. Coverage and JUnit output dropped.** jest wrote coverage to `coverage/` and JUnit to
`test-reports/` on every run. No workflow or script reads either (elaboration log, Q1), so the
infra vitest config collects neither. Adding `@vitest/coverage-v8` would be a new dependency for
output nobody uses. The PR description states the drop.

**D4. Type check in the test target.** `tsc --noEmit -p tsconfig.dev.json` runs first, because
a type error in a test file is a failure today under ts-jest and would otherwise pass silently
under vitest.

### Step 3: eslint 9 (requirements 4, 5)

**Versions, aligned in root, infra and website (requirement 4.5).** `eslint` ^9 (latest 9.x),
`typescript-eslint` ^8 (the meta package, replacing `@typescript-eslint/eslint-plugin` and
`@typescript-eslint/parser` ^7), `eslint-plugin-import` ^2.32, `eslint-plugin-prettier` ^5.5,
`eslint-config-prettier` ^10.1, `eslint-import-resolver-typescript` ^4.4, and `globals` for the
`env` replacements. The root's existing ranges win where they are newer. `syncpack list-mismatches`
must report none for these packages.

**Shared config shape.** Each package's `eslint.config.mjs` follows this pattern. The root,
infra and website files differ only where their `.eslintrc.json` differed.

```js
import { defineConfig, globalIgnores } from "eslint/config";
import tseslint from "typescript-eslint";
import importPlugin from "eslint-plugin-import";
import prettierRecommended from "eslint-plugin-prettier/recommended";
import globals from "globals";

export default defineConfig([
  globalIgnores([/* the package's ignorePatterns */]),
  importPlugin.flatConfigs.typescript,
  prettierRecommended, // before the rules block, matching eslintrc precedence
  {
    files: ["**/*.ts", "**/*.tsx"],
    plugins: { "@typescript-eslint": tseslint.plugin },
    languageOptions: {
      parser: tseslint.parser,
      ecmaVersion: 2018, // website: 2022
      sourceType: "module",
      parserOptions: { project: "./tsconfig.dev.json", tsconfigRootDir: import.meta.dirname },
      globals: { ...globals.node, ...globals.jest },
    },
    settings: {
      "import/parsers": { "@typescript-eslint/parser": [".ts", ".tsx"] },
      "import/resolver": { node: {}, typescript: { project: "./tsconfig.dev.json", alwaysTryTypes: true } },
    },
    rules: { /* the 16 rules copied verbatim from .eslintrc.json */ },
  },
]);
```

- `globals.jest` replaces `env.jest`. It covers vitest's globals (`describe`, `test`, `expect`,
  `beforeEach` and the rest). No enabled rule reads globals (`no-undef` is not on), so this only
  keeps the old intent.
- Ignores carry over exactly: infra `*.js`, `*.d.ts`, `node_modules/`, `*.generated.ts`,
  `coverage`; website adds `src/api/schema.d.ts`. In flat config these become `**/`-prefixed
  globs.
- Rule-equivalence check (requirement 4.2): for one representative file per package, compare
  `eslint --print-config <file>` on the old config (in a main worktree) with the new one. The
  root has no TS file of its own, so its representative is a scratch `lint-probe.ts` created at
  the root of each worktree for the comparison and deleted afterwards. Then
  confirm the 16 explicit rules have the same severity and options. Rules that come from plugin
  presets may differ only where the plugin version changed, and each such difference is listed
  in the PR.
- When eslint 9 or typescript-eslint 8 reports new errors on unchanged code (requirement 4.3),
  fix the code when the rule is right, otherwise set the rule's options to its v7 behavior. Each
  case goes in `divergences.md`.

**Lint commands (requirements 4.6, 5.4).** Infra `lint` becomes
`eslint --no-error-on-unmatched-pattern src test`, without `--fix`, so `pnpm lint` reports a
violation instead of rewriting it. A new infra `lint:fix` target runs the same command with
`--fix`. The infra `test` target's lint step keeps `--fix` (the unit asks for it), becoming
`eslint --fix --no-error-on-unmatched-pattern src test`, and the `git diff --exit-code` in every
gate catches any change it makes. `--ext` is gone in eslint 9, and the `files` glob selects
`.ts`/`.tsx`. Website `lint` and `lint:fix` are unchanged
(`eslint 'src/**/*.{ts,tsx,js,jsx}'`), since flat config accepts explicit globs. The file-scope
check runs `eslint --debug` on old and new configs, or compares the list of linted files, and
confirms that each package lints the same set.

**References (requirement 4.4).** Delete the three `.eslintrc.json` files. In the three
`.gitignore` files, `!/.eslintrc.json` becomes `!/eslint.config.mjs`. In the three `.npmignore`
files, `/.eslintrc.json` becomes `/eslint.config.mjs`. In infra `project.json`, the `lint` input
becomes `{projectRoot}/eslint.config.mjs`.

**Root lint target (requirement 5).** A new root `project.json`:

```json
{
  "name": "@aws-samples/smart-product-onboarding",
  "$schema": "node_modules/nx/schemas/project-schema.json",
  "targets": {
    "lint": {
      "executor": "nx:run-commands",
      "options": { "command": "eslint .", "cwd": "{workspaceRoot}" },
      "inputs": ["{workspaceRoot}/eslint.config.mjs", "{workspaceRoot}/*.{js,mjs,cjs,ts}"]
    }
  }
}
```

The root `lint` script becomes `nx run-many --target=lint --output-style=stream --nx-bail`. The
build confirms that `nx show projects` lists the root project, and that it does not get any other
target the run-many scripts would pick up.

**D7. Root lint scope.** The root has no JS or TS source outside `packages/`, so the root target
lints exactly one file, `eslint.config.mjs`. The root config therefore needs a non-typed block for
`**/*.{js,mjs,cjs}` with the import and prettier rules. Applying the typed `project` parser to a
`.mjs` file outside `tsconfig.dev.json` would error. The typed block stays on `**/*.ts` for any
root TS file added later. This meets requirement 5.1 and exercises the root config, which the
validation found was never run. It lints one file, which is all the root has.

### Step 4: lockfile and overrides (requirement 6)

1. In `$KIROCREW_SCRATCH/override-trial` (a worktree of the step 3 commit), empty `overrides:`,
   delete `pnpm-lock.yaml`, run `pnpm install`, then `pnpm audit --json`.
2. For each advisory still reported, add the narrowest override that moves the package to the
   first patched version inside the range its parent pins (expected: minimatch under nx 24 /
   `@nx/devkit`, `@vue/language-core` 2.2 and syncpack 13), then re-install and re-audit. Repeat
   until the audit is clean or only unfixable findings remain.
3. Check the tree for the forbidden versions in requirement 6.3 with `pnpm why cross-spawn`,
   `pnpm why minimatch`, `pnpm why effect` and `pnpm why glob`.
4. glob fallback (requirement 6.4): if `pnpm why glob` shows a version <= 14.0.5, add
   `glob@<=14.0.5: ">=14.0.6"`, run `pnpm install`, and confirm with `pnpm why glob` that only
   glob >= 14.0.6 remains before running lint and tests, so the checks exercise the overridden
   tree. If they break, remove the override, run `pnpm install` again, confirm `pnpm why glob`
   shows the earlier resolution, and after merge dismiss #604 with
   `gh api -X PATCH repos/aws-samples/aws-smart-product-onboarding/dependabot/alerts/604 -f state=dismissed -f dismissed_reason=tolerable_risk -f dismissed_comment="..."`
   giving the reason from the unit.
5. On the branch, write the final override set to `pnpm-workspace.yaml`, delete `pnpm-lock.yaml`,
   run `pnpm install` once, and commit. The scratch iterations do not touch the branch's lockfile.
6. The PR description gets a table with each kept override, the package that pins the vulnerable
   version and the advisory, plus the final `pnpm audit` output.

**D5. Why iterate in scratch.** Requirement 6.1 says the branch regenerates once against the
final dependency set. Running the trial-and-error in a scratch worktree keeps that true, and the
override set it finds is reproduced on the branch by one clean regeneration.

**Main moving (requirements 6.6, 6.7, 8.4).** `git fetch` and check
`git merge-base --is-ancestor origin/main HEAD` before step 5, before the template diff, before
each sandbox deploy and before merge. On any new main commit, whatever it touches, rebase onto
it. If the new commits touch a `package.json` or `pnpm-lock.yaml`, take main's lockfile and
re-run step 4.5. Then repeat the per-commit gates for the rebased commits, and record the rebase
in `divergences.md`. The end-to-end proof records the main SHA it starts from (`MAIN_SHA`), and
that SHA is the one deployed as the baseline and synthesized for the diff. A deploy whose
ancestry check fails is not run. This stops the branch deploy from rolling back a main change in
the standing sandbox, and keeps the test on the upgrade path that will actually merge.

### Step 5: CI and end-to-end proof (requirements 7-10)

**CI commit (requirements 7, 5.5).** `pr-build.yml` gains three steps after "Build and test the
website":
`pnpm exec nx run @aws-samples/smart-product-onboarding-infra:test --output-style=stream`,
`pnpm lint`, and a check that fails when tests or lint left a change
(`git diff --exit-code || { echo "lint or test modified tracked files"; exit 1; }`). All three
are plain commands, so a failure fails the job. Every existing step stays.

**Template diff (requirement 8).** In two clean worktrees (`origin/main` and the branch head),
run `pnpm install --frozen-lockfile` and
`env -u AWS_PROFILE -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_SESSION_TOKEN -u CDK_DEFAULT_ACCOUNT pnpm exec nx run @aws-samples/smart-product-onboarding-infra:synth --output-style=stream`.
The main worktree is checked out at the recorded `MAIN_SHA`. Both synths run without
credentials, so they produce environment-agnostic templates.

Normalisation is a `jq` program kept in `$KIROCREW_SCRATCH/template-diff/normalise.jq`. It sorts
keys (`-S`) and replaces a 64-character hex run with `<ASSET_HASH>` only where CDK writes asset
hashes:

- `S3Key` values and the `<hash>.zip` / `<hash>.json` object keys inside `Fn::Sub` and `Fn::Join`
  strings that name the CDK assets bucket;
- `ImageUri` values and other strings naming the CDK container assets repository, for the
  `:<hash>` tag;
- `Metadata` `aws:asset:path` (`asset.<hash>`) and `aws:asset:property` neighbours;
- BucketDeployment `SourceObjectKeys` items.

Every other string is left as it is. Before the real diff, two controls run: copy the main
template, change a 64-character hex value in a property outside those locations (for example a
Lambda environment variable), and confirm the normalised diff shows it; and list every 64-hex run
that survives normalisation in the branch template, with its JSON path, so an asset hash the
program missed is visible instead of hidden. Then `diff -u` the normalised templates. Each
remaining difference is classified by cause (an `aws-cdk-lib` construct change, a
custom-resource runtime bump, cdk-nag metadata) in the PR. A difference that changes a resource's
properties beyond what the library version explains is a finding, raised before deploy.

**Website smoke (requirement 9).** Fetch
`s3://<ConfigurationBucket>/frontend/runtime-config.json` (the bucket name comes from the stack
output `ConfigurationBucket`) into `packages/website/public/runtime-config.json`, which
`packages/website/.gitignore` already excludes (`public/runtime-config*.json`, line 31). Build the website,
start `vite preview --host 127.0.0.1 --port 4173 --strictPort`, and run a Playwright script from
`$KIROCREW_SCRATCH` (Playwright installed there, not in the repo). The script loads the page,
waits for the sign-in form's email field, and fails on any `console` message of type `error` or
any `pageerror`. Stop the preview server afterwards.

**Sandbox deploy (requirement 10).** The developer gives the account at deploy time. The build
checks `aws sts get-caller-identity` against it, keeps the ID only in the shell, and sets
`CDK_DEFAULT_REGION=us-east-1`.

```mermaid
sequenceDiagram
  participant B as Build shell
  participant S as Sandbox stack
  participant C as Cognito
  B->>S: deploy main (clean worktree of origin/main)
  B->>C: admin-create-user (temp email, generated password, SUPPRESS)
  B->>C: admin-set-user-password --permanent
  Note over B: trap deletes the user on EXIT
  B->>S: smoke run 1 (website + generateProduct)
  B->>S: deploy branch over the same stack
  B->>S: smoke run 2
  B->>C: admin-delete-user (trap)
```

- Deploy: `pnpm exec nx run @aws-samples/smart-product-onboarding-infra:deploy --output-style=stream`,
  from a clean worktree at `MAIN_SHA` first, then from the branch worktree, each preceded by the
  ancestry check, against the same stack name
  (`smart-product-onboarding`, no branch prefix; the build confirms `getBranchPrefix` returns
  empty in both worktrees so the in-place update hits the existing stack).
- Temporary user (requirements 10.4-10.6): one shell script in `$KIROCREW_SCRATCH` creates the
  user, sets `trap '<admin-delete-user>' EXIT` before anything else can fail, and runs both smoke
  runs and the branch deploy between them. The password comes from
  `openssl rand -base64 24` plus a fixed symbol and digit to meet the pool's policy. It lives in a
  shell variable and is passed to the AWS CLI as an argument, never echoed. The script runs with
  `set +x`. After the script ends, the build confirms with `admin-get-user` that the user is gone.
- Smoke calls (requirement 10.3), each run:
  1. The website smoke above, then a signed-in check: the Playwright script signs in with the
     temporary user and waits for the post-sign-in view, again failing on console errors. The
     password reaches the script through an environment variable set only for that process.
  2. API: `initiate-auth --auth-flow USER_PASSWORD_AUTH` for an ID token. For each image of
     `samples/B074M5HPBD`, call `uploadFile` and PUT the image to the presigned URL. Then call
     `generateProduct` with the object keys and `metadata.txt`. Pass when the response is 200 with
     a non-empty title and description.
- The stack stays up (requirement 10.7). The PR records each run's outcome, the template diff
  summary and the deploy durations, with the account ID removed (requirement 10.8).

**D6. Secrets in the proof.** Each exact-value search runs where the value is available and
prints only counts, never the value or matching lines.

- **Password (requirement 10.6).** The password exists only inside `run.sh`. The script sends its
  own output to `$KIROCREW_SCRATCH/smoke/run.log`. Before it exits (in the same `EXIT` trap that
  deletes the user, after the delete), it runs `grep -cF -- "$PW"` over `run.log`,
  `git grep -cF -- "$PW"` over the tracked tree, and
  `git log -p --format=%B origin/main..HEAD | grep -cF -- "$PW"`. Any non-zero count fails the
  script. The PR description is written afterwards from `run.log` alone, so it cannot contain the
  password.
- **Account ID (requirement 1.13).** The developer gives the account ID in the build chat, so each
  check command carries it as an argument. Before the PR is opened: `git grep -cF` over the
  tracked tree, `git log -p --format=%B origin/main..HEAD | grep -cF`, and `grep -cF` over the PR
  body draft in `$KIROCREW_SCRATCH`. Every count must be zero. The ID is never written to a file
  in the repository or in scratch.
- **Structural control.** Separately, `gitleaks git --log-opts="origin/main..HEAD"` with the repo
  config must report nothing, which catches IDs in ARN or account-key form that the exact search
  would miss if a different account leaked.

### Lifecycle gates (requirement 12)

- Before merge: run the `unit-completion` check the unit names and record its result in the PR.
- After merge: `gh api 'repos/aws-samples/aws-smart-product-onboarding/dependabot/alerts?state=open'`.
  Alerts can take minutes to refresh after a lockfile change, so the read repeats every 10 minutes
  for up to an hour before a remaining alert counts as a finding (requirement 12.3). If #604 is
  the only one left and the glob fallback was used, dismiss it as described in step 4, then read
  again.

## Done-check

| Check | How it is verified | Where it runs |
|-------|--------------------|---------------|
| Each commit green | clean `git worktree add --detach <commit>`, then `pnpm install --frozen-lockfile`, `pnpm test`, lint, `git diff --exit-code` | local, `$KIROCREW_SCRATCH` |
| Branch contains baseline main | `git merge-base --is-ancestor $MAIN_SHA HEAD` before diff and each deploy | local |
| No secret values | exact-value counts for the account ID and password are zero; gitleaks over the branch commits is clean | local, inside `run.sh` for the password |
| Hook installs and blocks | fresh clone, `pnpm install`, synthetic finding blocks commit, no-gitleaks PATH blocks with message | local, `$KIROCREW_SCRATCH` |
| Baseline clean | `gitleaks git .` and `gitleaks dir .` on a clean checkout report nothing | local |
| Empty-store install | `pnpm install --store-dir <empty>` exit 0, no `ERR_PNPM_IGNORED_BUILDS` | local |
| Lint covers all packages | `pnpm lint` output names the root, infra and website `lint` targets | local and `pr-build` |
| Audit | `pnpm audit` clean or each finding explained | local, result in PR |
| CI | `pr-build` green with gitleaks, infra test and lint steps | GitHub Actions on the PR |
| Template diff | normalised `diff -u` of main and branch synth, every difference explained | local, result in PR |
| Website and API smoke | Playwright and the API sequence pass on main, then on the branch | local against the sandbox stack in us-east-1 |
| Temporary user removed | `admin-get-user` returns `UserNotFoundException` | sandbox |
| unit-completion | its own result | local, result in PR |
| Alerts closed | live `gh api` read on main after merge | GitHub API |

## Error handling

- A failing per-commit gate stops the step. The fix goes into that step's commit (amend before
  push, or a fixup commit squashed before the PR), so the one-commit-per-step order holds.
- A smoke failure on main means the baseline is broken before this unit's changes. The build
  records it as a finding and stops before deploying the branch, since a branch result would then
  prove nothing.
- A smoke failure on the branch after a passing main run is a regression from this unit. The build
  investigates it and does not merge.
- A deploy failure leaves the stack in CloudFormation's rollback state. The build reads the stack
  events, fixes the cause, and redeploys. It never deletes the stack.
- If the post-merge alert read still shows an alert after an hour, that is a finding for the
  developer, and the unit is not marked done.

## Testing strategy

There are no new unit tests. The unit changes tooling, so the existing suites are the regression
tests: the six infra test files, the website and root vitest suites, and the Python suites that
`pnpm test` runs through Nx. Four checks need a positive control so a vacuous pass is caught:

- the gitleaks account-ID rule must catch each of the five fixture forms (requirement 1.3);
- the hook must block a commit with a staged finding (requirement 1.8);
- vitest must report 6 files with the same test count as jest (requirement 3.1);
- `pnpm lint` itself, the command contributors and CI run, must show all three targets ran and
  must exit non-zero on a planted fixable error, leaving the planted file unchanged
  (requirements 5.3, 5.4);
- the gate's `git diff --exit-code` must fail when the infra `test` target's `--fix` rewrites a
  planted fixable error (requirement 5.5);
- the template normalisation must leave a planted non-asset hex change visible (requirement 8.3).

## Decisions settled at design review

- **D7 (root lint lints one file).** Kept: it follows from requirement 5.1 and the measured root
  contents.
- **Steering file.** `.kiro/steering/tech.md` is updated in the step 1 commit (pnpm 12,
  requirement 2.9) and the step 2 commit (Vitest, requirement 3.7).
