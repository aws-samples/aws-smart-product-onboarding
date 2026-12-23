# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Tests for pr-report.py, junit-counts.py and the permissions of branch-env.yml (plain text, no YAML library).

Run: python3 -m unittest discover -s .github/scripts/tests
"""

import importlib.util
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
    def __init__(self, comments=()):
        self.comments, self.calls = [list(comments)], []

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        return self.comments.pop(0) if method == "GET" and self.comments else {}


class PrReportTests(unittest.TestCase):
    def setUp(self):
        self._env = {k: os.environ.get(k) for k in ("GITHUB_REPOSITORY", "GITHUB_SERVER_URL", "GITHUB_RUN_ID")}
        os.environ.update(GITHUB_REPOSITORY=REPO, GITHUB_SERVER_URL="https://github.com", GITHUB_RUN_ID="51389608980")

    def tearDown(self):
        for k, v in self._env.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v

    def test_status_names_the_context_and_links_the_run(self):
        gh = FakeGitHub()
        pr_report.main(["status", "--sha", SHA, "--state", "pending", "--description", "Deploying pr-175"], call=gh)
        method, path, body = gh.calls[0]
        self.assertEqual((method, path), ("POST", f"/repos/{REPO}/statuses/{SHA}"))
        self.assertEqual(body["context"], "branch-env / deploy+e2e")
        self.assertEqual(body["target_url"], f"https://github.com/{REPO}/actions/runs/51389608980")

    def test_status_refuses_bad_input(self):
        for argv in (
            ["--sha", "abc", "--state", "pending", "--description", "x"],
            ["--sha", SHA, "--state", "done", "--description", "x"],
            ["--sha", SHA, "--state", "failure", "--description", "role arn:aws:iam::123456789012:role/x\nmore"],
        ):
            with self.subTest(argv=argv):
                gh = FakeGitHub()
                self.assertEqual(pr_report.main(["status", *argv], call=gh), 1)
                self.assertEqual(gh.calls, [])

    def test_comment_is_created_once_then_updated_in_place(self):
        gh = FakeGitHub(comments=[{"id": 9, "body": "unrelated", "user": {"login": "someone"}}])
        argv = ["comment", "--pr", "175", "--env", "pr-175", "--result", "success", "--passed", "13", "--failed", "0"]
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
        pr_report.main(["comment", "--pr", "175", "--env", "pr-175", "--result", "failure"], call=gh)
        self.assertEqual(gh.calls[-1][0], "POST")

    def test_comment_without_counts_says_e2e_did_not_run(self):
        body = pr_report.comment_body("pr-175", "failure")
        self.assertIn("e2e: did not run.", body)
        self.assertNotRegex(body, r"arn:aws|[0-9]{12}")

    def test_comment_refuses_bad_input(self):
        for argv in (["--env", "demo", "--result", "success"], ["--env", "pr-1", "--result", "ok"]):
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
                # the job with AWS credentials cannot write to the PR or its statuses
                self.assertNotIn(p.get("statuses"), {"write"}, name)
                self.assertNotIn(p.get("pull-requests"), {"write"}, name)
        self.assertEqual(perms["report"], {"contents": "read", "statuses": "write", "pull-requests": "write"})
        self.assertEqual(perms["authorize"].get("statuses"), "write")
        self.assertNotEqual(perms["authorize"].get("pull-requests"), "write")
        self.assertNotIn("id-token", perms["authorize"])

    def test_parser_catches_a_widened_deploy_job(self):
        deploy = jobs(self.TEXT)["deploy"]
        self.assertEqual(deploy.count("      pull-requests: read\n"), 1)
        perms = permissions(deploy.replace("      pull-requests: read\n", "      pull-requests: write\n"))
        self.assertEqual(perms.get("pull-requests"), "write")  # so the least-privilege test would fail on it


if __name__ == "__main__":
    unittest.main()
