# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Tests for pr-report.py, junit-counts.py and the permissions of branch-env.yml (plain text, no YAML library).

Run: python3 -m unittest discover -s .github/scripts/tests
"""

import contextlib
import importlib.util
import io
import os
import pathlib
import re
import unittest

SCRIPTS = pathlib.Path(__file__).resolve().parents[1]
WORKFLOWS = SCRIPTS.parent / "workflows"
FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"


def load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pr_report = load("pr_report", "pr-report.py")
junit_counts = load("junit_counts", "junit-counts.py")
REPO = "aws-samples/aws-smart-product-onboarding"
SHA = "0123456789abcdef0123456789abcdef01234567"


class FakeGitHub:
    """Answers GETs with `responses` in order (default: one comment listing); records every call."""

    def __init__(self, comments=(), responses=None):
        self.responses = list(responses) if responses is not None else [list(comments)]
        self.calls = []

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        return self.responses.pop(0) if method == "GET" and self.responses else {}


class PrReportTests(unittest.TestCase):
    def setUp(self):
        self._env = {k: os.environ.get(k) for k in ("GITHUB_REPOSITORY", "GITHUB_SERVER_URL", "GITHUB_RUN_ID")}
        os.environ.update(GITHUB_REPOSITORY=REPO, GITHUB_SERVER_URL="https://github.com", GITHUB_RUN_ID="51389608980")

    def tearDown(self):
        for k, v in self._env.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v

    def check(self, *argv, existing=()):
        gh = FakeGitHub(responses=[{"check_runs": list(existing)}])
        rc = pr_report.main(["check", "--sha", SHA, *argv], call=gh)
        return rc, gh

    def test_first_check_is_created_on_the_head_sha(self):
        rc, gh = self.check("--kind", "deploying", "--env", "pr-175")
        self.assertEqual(rc, 0)
        self.assertEqual(
            gh.calls[0][:2],
            (
                "GET",
                f"/repos/{REPO}/commits/{SHA}/check-runs?check_name=Branch%20env%3A%20deploy%20%2B%20e2e&filter=latest",
            ),
        )
        method, path, body = gh.calls[-1]
        self.assertEqual((method, path), ("POST", f"/repos/{REPO}/check-runs"))
        self.assertEqual(body["name"], "Branch env: deploy + e2e")
        self.assertEqual((body["head_sha"], body["status"]), (SHA, "in_progress"))
        self.assertNotIn("conclusion", body)
        self.assertEqual(body["details_url"], f"https://github.com/{REPO}/actions/runs/51389608980")

    def test_later_updates_patch_the_same_check(self):
        ours = {"id": 77, "name": "Branch env: deploy + e2e", "app": {"slug": "github-actions"}}
        _, gh = self.check("--kind", "success", "--env", "pr-175", "--passed", "13", "--failed", "0", existing=[ours])
        method, path, body = gh.calls[-1]
        self.assertEqual((method, path), ("PATCH", f"/repos/{REPO}/check-runs/77"))
        self.assertEqual((body["status"], body["conclusion"]), ("completed", "success"))
        self.assertIn("13 passed, 0 failed", body["output"]["summary"])
        self.assertIn("`pr-175`", body["output"]["summary"])

    def test_a_check_from_another_app_is_not_updated(self):
        other = {"id": 5, "name": "Branch env: deploy + e2e", "app": {"slug": "some-other-app"}}
        _, gh = self.check("--kind", "failure", "--env", "pr-175", existing=[other])
        self.assertEqual(gh.calls[-1][0], "POST")

    def test_conclusions(self):
        expected = {
            "refused": "action_required",
            "docs-only": "success",
            "docs-branch": "failure",
            "success": "success",
            "failure": "failure",
            "cancelled": "cancelled",
            "not-deployed": "cancelled",
        }
        for kind, conclusion in expected.items():
            with self.subTest(kind=kind):
                body = pr_report.check_payload(kind, "pr-1")
                self.assertEqual((body["status"], body["conclusion"]), ("completed", conclusion))
        self.assertIn("/deploy-env <full head sha>", pr_report.check_payload("refused")["output"]["summary"])
        self.assertIn("Run workflow", pr_report.check_payload("refused")["output"]["summary"])
        self.assertEqual(
            pr_report.check_payload("docs-only")["output"]["title"], "No deployable change: only docs changed"
        )
        self.assertNotIn("conclusion", pr_report.check_payload("approval", "pr-1"))

    def test_check_refuses_bad_input(self):
        for argv in (
            ["--sha", "abc"],
            ["--kind", "done"],
            ["--kind", "success", "--env", "arn:aws:iam::123456789012:x"],
        ):
            with self.subTest(argv=argv):
                full = {"--sha": SHA, "--kind": "deploying", "--env": "pr-1"}
                full.update(dict(zip(argv[::2], argv[1::2])))
                gh = FakeGitHub()
                self.assertEqual(pr_report.main(["check", *[x for kv in full.items() for x in kv]], call=gh), 1)
                self.assertEqual([c for c in gh.calls if c[0] != "GET"], [])

    def test_docs_only(self):
        def files(*names, prev=None):
            return [{"filename": n, **({"previous_filename": prev} if prev else {})} for n in names]

        cases = [
            (files("README.md", "documentation/cicd-roles.md", "packages/infra/README.md"), True),
            (files("README.md", "packages/infra/src/main.ts"), False),
            (files("documentation/diagrams/x.png"), True),
            (files("docs.md", prev="src/app.py"), False),  # a rename out of code is a code change
            ([], False),  # an empty PR is not "docs only"
        ]
        for listing, expected in cases:
            with self.subTest(listing=listing):
                self.assertIs(pr_report.docs_only(REPO, "1", FakeGitHub(responses=[listing])), expected)

    def test_branch_plan(self):
        cases = [
            # branch, docs-only diff, expected (rule, plan)
            ("feat/search", False, ("feat", "deploy")),
            ("fix/teardown-logs", False, ("fix", "deploy")),
            ("chore/bump-cdk", False, ("chore", "deploy")),
            ("dev/try-a-model", False, ("dev", "deploy")),
            ("feat/readme-only", True, ("feat", "docs-only")),  # a docs-only diff still skips, as before
            ("docs/agents-guide", True, ("docs", "docs-only")),
            ("docs/sneaky-code", False, ("docs", "docs-branch")),  # a code change cannot skip e2e by its name
            ("patch-1", False, ("other", "deploy")),  # a web edit's branch: deploys behind the author gate
            ("feature/x", False, ("other", "deploy")),  # near-miss prefixes are not docs/ either
            ("docs", False, ("other", "deploy")),
            ("Docs/x", False, ("other", "deploy")),
            ("patch-2", True, ("other", "docs-only")),
        ]
        for branch, only_docs, expected in cases:
            with self.subTest(branch=branch, only_docs=only_docs):
                self.assertEqual(pr_report.branch_plan(branch, only_docs), expected)

    def test_plan_command_reads_the_head_branch_and_the_files(self):
        for branch, listing, out in [
            ("docs/x", [{"filename": "packages/infra/src/main.ts"}], "rule=docs\nplan=docs-branch\n"),
            ("docs/x", [{"filename": "README.md"}], "rule=docs\nplan=docs-only\n"),
            ("patch-1", [{"filename": "packages/infra/src/main.ts"}], "rule=other\nplan=deploy\n"),
            ("fix/y", [{"filename": "packages/infra/src/main.ts"}], "rule=fix\nplan=deploy\n"),
        ]:
            with self.subTest(branch=branch, listing=listing):
                gh = FakeGitHub(responses=[{"head": {"ref": branch}}, listing])
                with contextlib.redirect_stdout(io.StringIO()) as stdout:
                    self.assertEqual(pr_report.main(["plan", "--pr", "12"], call=gh), 0)
                self.assertEqual(stdout.getvalue(), out)
                self.assertEqual(gh.calls[0][:2], ("GET", f"/repos/{REPO}/pulls/12"))
        self.assertEqual(pr_report.main(["plan", "--pr", "x"], call=FakeGitHub()), 1)

    def test_docs_branch_check_fails_and_says_where_to_move_the_change(self):
        body = pr_report.check_payload("docs-branch", rule="docs")
        self.assertEqual((body["status"], body["conclusion"]), ("completed", "failure"))
        summary = body["output"]["summary"]
        self.assertIn("`feat/`, `fix/`, `chore/` or `dev/` branch", summary)
        self.assertIn(pr_report.RULES["docs"], summary)

    def test_check_summary_names_the_rule(self):
        for kind, env in [("deploying", "pr-1"), ("success", "pr-1"), ("refused", ""), ("docs-only", "")]:
            for rule in pr_report.RULES:
                with self.subTest(kind=kind, rule=rule):
                    summary = pr_report.check_payload(kind, env, rule=rule)["output"]["summary"]
                    self.assertIn(pr_report.RULES[rule], summary)
        self.assertNotIn("Branch rule", pr_report.check_payload("success", "pr-1")["output"]["summary"])
        with self.assertRaises(ValueError):
            pr_report.check_payload("success", "pr-1", rule="patch-1")  # only known rules, never a branch name

    def test_comment_is_created_once_then_updated_in_place(self):
        gh = FakeGitHub(comments=[{"id": 9, "body": "unrelated", "user": {"login": "someone"}}])
        argv = ["comment", "--pr", "175", "--env", "pr-175", "--kind", "success", "--passed", "13", "--failed", "0"]
        pr_report.main(argv, call=gh)
        self.assertEqual(gh.calls[-1][:2], ("POST", f"/repos/{REPO}/issues/175/comments"))
        body = gh.calls[-1][2]["body"]
        self.assertIn(pr_report.MARKER, body)
        self.assertIn("`pr-175`", body)
        self.assertIn("13 passed, 0 failed", body)
        self.assertIn("/actions/runs/51389608980", body)
        # the second run finds its own sticky comment and edits it
        gh = FakeGitHub(comments=[{"id": 42, "body": body, "user": {"login": "github-actions[bot]"}}])
        pr_report.main(argv, call=gh)
        self.assertEqual(gh.calls[-1][:2], ("PATCH", f"/repos/{REPO}/issues/comments/42"))

    def test_a_marker_from_someone_else_is_not_edited(self):
        forged = {"id": 7, "body": pr_report.MARKER, "user": {"login": "someone"}}
        gh = FakeGitHub(comments=[forged])
        pr_report.main(["comment", "--pr", "175", "--env", "pr-175", "--kind", "failure"], call=gh)
        self.assertEqual(gh.calls[-1][0], "POST")

    def test_comment_without_counts_says_e2e_did_not_run(self):
        body = pr_report.comment_body("pr-175", "failure")
        self.assertIn("e2e: did not run.", body)
        self.assertNotRegex(body, r"arn:aws|[0-9]{12}")

    def test_comment_refuses_bad_input(self):
        for argv in (["--env", "demo", "--kind", "success"], ["--env", "pr-1", "--kind", "ok"]):
            with self.subTest(argv=argv):
                gh = FakeGitHub()
                self.assertEqual(pr_report.main(["comment", "--pr", "1", *argv], call=gh), 1)
                self.assertEqual(gh.calls, [])


class JunitCountsTests(unittest.TestCase):
    def test_recorded_pytest_report(self):
        # recorded from `pytest e2e --junitxml` with no deployment: 1 offline test passed, 9 errored
        path = FIXTURES / "e2e-junit.xml"
        self.assertIn('name="pytest tests"', path.read_text())  # pytest's own wrapper, not a hand-written file
        self.assertEqual(junit_counts.counts(str(path)), {"passed": 1, "failed": 9})

    def test_missing_report_prints_nothing(self):
        self.assertIsNone(junit_counts.counts(str(FIXTURES / "missing.xml")))


def jobs(text: str) -> dict:
    """Job name -> its block, for the top-level `jobs:` map."""
    body = text.split("\njobs:\n", 1)[1]
    parts = re.split(r"\n  ([a-z][a-z0-9-]*):\n", "\n" + body)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def permissions(block: str) -> dict:
    m = re.search(r"\n    permissions:\n((?:      [a-z-]+: [a-z]+.*\n)+)", block + "\n")
    return dict(re.findall(r"      ([a-z-]+): ([a-z]+)", m.group(1))) if m else {}


class BranchEnvPermissionTests(unittest.TestCase):
    TEXT = (WORKFLOWS / "branch-env.yml").read_text()

    def test_workflow_default_is_no_permissions(self):
        self.assertRegex(self.TEXT, r"\npermissions: \{\}\n")

    def test_least_privilege_per_job(self):
        perms = {name: permissions(block) for name, block in jobs(self.TEXT).items()}
        self.assertEqual(set(perms), {"authorize", "deploy", "report"})  # positive control: the parser saw them
        self.assertEqual(perms["deploy"].get("id-token"), "write")
        for name, p in perms.items():
            if p.get("id-token") == "write":
                # the job with AWS credentials cannot write to the PR or its checks
                for scope in ("checks", "statuses", "pull-requests"):
                    self.assertNotEqual(p.get(scope), "write", f"{name}: {scope}")
            self.assertNotEqual(p.get("statuses"), "write", name)  # the check run replaced the commit status
        self.assertEqual(perms["report"], {"contents": "read", "checks": "write", "pull-requests": "write"})
        self.assertEqual(perms["authorize"].get("checks"), "write")
        self.assertNotEqual(perms["authorize"].get("pull-requests"), "write")
        self.assertNotIn("id-token", perms["authorize"])

    def test_parser_catches_a_widened_deploy_job(self):
        deploy = jobs(self.TEXT)["deploy"]
        self.assertEqual(deploy.count("      pull-requests: read\n"), 1)
        perms = permissions(deploy.replace("      pull-requests: read\n", "      pull-requests: write\n"))
        self.assertEqual(perms.get("pull-requests"), "write")  # so the least-privilege test would fail on it


def pull_request_triggered(text: str) -> bool:
    on = re.search(r"(?:^|\n)on:\n((?:  .*\n|\n)+)", text)
    return bool(on and re.search(r"^  pull_request(_target)?:", on.group(1), re.MULTILINE))


# The AI review lanes post their own "AI review: ..." checks from ai-review.yml, which GitHub runs only with a
# read-only token for fork PRs; a same-repository author already has write access. Listed by name so any other
# pull_request workflow that gains these scopes fails the test.
CHECK_WRITERS_ALLOWED = {"ai-review.yml": {"checks"}}


class NoPullRequestWorkflowWritesChecks(unittest.TestCase):
    """A pull_request workflow must not be able to post (and so fake) the required branch env check."""

    def test_no_pull_request_workflow_has_checks_or_statuses_write(self):
        seen = []
        for path in sorted(WORKFLOWS.glob("*.yml")):
            text = path.read_text()
            if not pull_request_triggered(text):
                continue
            seen.append(path.name)
            for scope in ("checks", "statuses"):
                if scope in CHECK_WRITERS_ALLOWED.get(path.name, set()):
                    continue
                self.assertNotRegex(text, rf"\n\s+{scope}: write", f"{path.name} grants {scope}: write")
        self.assertIn("pr-build.yml", seen)  # positive control: the trigger detection found the PR workflows
        self.assertNotIn("branch-env.yml", seen)  # it runs from main (workflow_run / workflow_dispatch)

    def test_detection_catches_a_pull_request_workflow_writing_checks(self):
        fake = "on:\n  pull_request:\n    types: [opened]\n\njobs:\n  x:\n    permissions:\n      checks: write\n"
        self.assertTrue(pull_request_triggered(fake))
        self.assertRegex(fake, r"\n\s+checks: write")


if __name__ == "__main__":
    unittest.main()
