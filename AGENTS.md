# Agent guide

Read [`aidlc/lessons.md`](aidlc/lessons.md) before you plan or build; it holds what earlier sprints learned. [CONTRIBUTING.md](CONTRIBUTING.md) describes the full flow.

- **Sprint work.** A sprint's plan is in `aidlc/sprints/<sprint>/` and each unit's spec in `.kiro/specs/<spec>/`. Leave the plan folder unchanged; the sprint tooling owns it. Follow the Autonomy contract at the top of the spec's `tasks.md`, and record premises that prove wrong under `## Findings` and in `divergences.md` next to the spec.
- **Before you push**, run the checks you can for what you changed (`pnpm lint`, `pnpm test`, the infra synth, generated-code regeneration; see CONTRIBUTING.md). If you can deploy to a sandbox account, you can also run the e2e suite in `e2e/`.
- **Run the SAST checks before you open the PR and before every push to it** (gitleaks and cdk-nag; commands in CONTRIBUTING.md), so CI does not find a leaked secret or an infrastructure finding after the fact.
- **Done is decided on the PR.** Open a PR to `main` (not a draft, so the AI review runs) and wait on the latest commit until `build` and `Branch env: deploy + e2e` pass and both `AI review:` lanes have reported. Fix each real AI review finding with a new commit, or reply with the reason it does not hold.
- **A person approves and merges every PR.** Do not merge or change repository settings.
