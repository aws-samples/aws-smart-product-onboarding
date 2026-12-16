"""Regression checks for the PR secret scans in .github/workflows/pr-build.yml.

Each test builds a scratch git repository, puts a fake secret where the scan must
find it, and runs the same gitleaks command the workflow runs. The fake secret is
allowlisted for this file in .gitleaks.toml; scratch paths do not match that
allowlist, so gitleaks must report it there.
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
CONFIG = REPO_ROOT / ".gitleaks.toml"
FAKE_AWS_KEY = "AKIAABCDEFGHIJKLMNOP"


def run(command, cwd, stdin=None):
    return subprocess.run(command, cwd=cwd, input=stdin, text=True, capture_output=True)


def git(repo, *args):
    result = run(["git", *args], repo)
    if result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed:\n{result.stderr}")
    return result.stdout.strip()


def gitleaks(repo, *args, stdin=None):
    result = run(
        ["gitleaks", *args, "--config", str(CONFIG), "--redact", "--no-banner"],
        repo,
        stdin=stdin,
    )
    return result.returncode, result.stdout + result.stderr


class GitleaksScanTestCase(unittest.TestCase):
    def setUp(self):
        if shutil.which("gitleaks") is None:
            self.skipTest("gitleaks is not on PATH")
        self.repo = Path(tempfile.mkdtemp(prefix="gitleaks-scan-test-"))
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.email", "test@example.com")
        git(self.repo, "config", "user.name", "Test")

    def commit_file(self, path, content, message):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        git(self.repo, "add", path)
        git(self.repo, "commit", "-q", "-m", message)


class MergeResolutionScanTest(GitleaksScanTestCase):
    """A secret saved only while resolving a conflict must fail the history scan."""

    def test_merge_only_secret_is_found_with_merge_diffs_enabled(self):
        self.commit_file("conflict.txt", "base\n", "base")
        git(self.repo, "checkout", "-q", "-b", "feature")
        self.commit_file("conflict.txt", "feature\n", "feature edit")
        git(self.repo, "checkout", "-q", "main")
        self.commit_file("conflict.txt", "main\n", "main change")
        base = git(self.repo, "rev-parse", "HEAD")

        git(self.repo, "checkout", "-q", "feature")
        merge = run(["git", "merge", "main"], self.repo)
        self.assertNotEqual(merge.returncode, 0, "the fixture must conflict")
        self.commit_file("conflict.txt", f"resolved with {FAKE_AWS_KEY}\n", "merge main")
        head = git(self.repo, "rev-parse", "HEAD")

        # Positive control: without a merge-diff option the merge patch is skipped,
        # so the secret is absent from everything the scan reads.
        code, output = gitleaks(self.repo, "git", f"--log-opts={base}..{head}")
        self.assertEqual(code, 0, output)
        self.assertIn("no leaks found", output)

        # The workflow's scan must fail on the same range.
        code, output = gitleaks(self.repo, "git", f"--log-opts=-m {base}..{head}")
        self.assertNotEqual(code, 0, output)
        self.assertIn("leaks found", output)


if __name__ == "__main__":
    unittest.main()
