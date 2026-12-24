# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Tests for deps-cooldown.py. Run: python3 -m unittest discover -s .github/scripts/tests"""

import importlib.util
import pathlib
import tomllib
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "deps-cooldown.py"
spec = importlib.util.spec_from_file_location("deps_cooldown", SCRIPT)
dc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dc)

PNPM_LOCK = """\
lockfileVersion: '9.0'

importers:

  .:
    devDependencies:
      left-pad:
        specifier: ^1.0.0
        version: 1.3.0

packages:

  '@scope/pkg@2.0.1':
    resolution: {integrity: sha512-x}

  left-pad@1.3.0:
    resolution: {integrity: sha512-y}

  from-git@https://codeload.github.com/o/r/tar.gz/abc:
    resolution: {tarball: https://codeload.github.com/o/r/tar.gz/abc}

snapshots:

  '@scope/pkg@2.0.1(peer@1.0.0)':
    dependencies:
      peer: 1.0.0

  left-pad@9.9.9: {}
"""

UV_LOCK = """\
version = 1
revision = 3
requires-python = ">=3.12"

[options]
exclude-newer = "2026-12-17T00:00:00Z"

[options.exclude-newer-package]
boto3 = "2026-12-22T20:25:38Z"

[manifest]
members = ["app"]

[[package]]
name = "app"
version = "1.0.0"
source = { editable = "." }

[[package]]
name = "boto3"
version = "1.45.7"
source = { registry = "https://pypi.org/simple" }
sdist = { url = "https://x/boto3.tar.gz", hash = "sha256:a", size = 1, upload-time = "2026-12-22T20:25:37.606Z" }
wheels = [
    { url = "https://x/boto3.whl", hash = "sha256:b", size = 1, upload-time = "2026-12-22T20:25:36.412Z" },
]

[[package]]
name = "six"
version = "1.17.0"
source = { registry = "https://pypi.org/simple" }
wheels = [
    { url = "https://x/six.whl", hash = "sha256:c", size = 1, upload-time = "2024-12-04T17:35:26Z" },
]
"""


class PnpmConfigTest(unittest.TestCase):
    def test_every_locked_registry_entry_is_exempt_and_the_age_is_in_minutes(self):
        out = dc.pnpm_config(PNPM_LOCK, 7)
        self.assertEqual(
            out.splitlines(),
            ["minimumReleaseAge: 10080", "minimumReleaseAgeExclude:", '  - "@scope/pkg@2.0.1"', '  - "left-pad@1.3.0"'],
        )

    def test_snapshot_and_importer_entries_are_not_read(self):
        out = dc.pnpm_config(PNPM_LOCK, 1)
        self.assertNotIn("9.9.9", out)  # only the packages section names locked versions
        self.assertNotIn("from-git", out)  # no release date to compare


class UvArgsTest(unittest.TestCase):
    def test_a_package_locked_after_the_cutoff_keeps_its_version(self):
        args = dc.uv_args(UV_LOCK, "2026-12-17T00:00:00Z")
        # newest file of the locked version plus one second, so the locked version stays a candidate
        self.assertEqual(args, ["--exclude-newer-package=boto3=2026-12-22T20:25:38Z"])

    def test_nothing_is_exempt_when_every_locked_version_is_older(self):
        self.assertEqual(dc.uv_args(UV_LOCK, "2026-12-23T00:00:00Z"), [])


class UvVerifyTest(unittest.TestCase):
    CUTOFF = "2026-12-17T00:00:00Z"

    def test_a_young_version_that_was_already_locked_passes(self):
        self.assertEqual(dc.uv_verify(UV_LOCK, UV_LOCK, self.CUTOFF), [])

    def test_a_young_version_new_to_the_lockfile_fails(self):
        before = UV_LOCK.replace('version = "1.45.7"', 'version = "1.45.2"')
        self.assertEqual(
            dc.uv_verify(UV_LOCK, before, self.CUTOFF), ["boto3==1.45.7 (uploaded 2026-12-22T20:25:36Z)"]
        )

    def test_an_old_version_new_to_the_lockfile_passes(self):
        before = UV_LOCK.replace('version = "1.17.0"', 'version = "1.16.0"')
        self.assertEqual(dc.uv_verify(UV_LOCK, before, self.CUTOFF), [])

    def test_the_command_exits_non_zero_on_a_young_version(self):
        import contextlib
        import io
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            new, old = pathlib.Path(d, "uv.lock"), pathlib.Path(d, "old.lock")
            new.write_text(UV_LOCK)
            old.write_text(UV_LOCK.replace('version = "1.45.7"', 'version = "1.45.2"'))
            with contextlib.redirect_stdout(io.StringIO()) as out:
                rc = dc.main(["uv-verify", "--lock", str(new), "--before", str(old), "--cutoff", self.CUTOFF])
        self.assertEqual(rc, 1)
        self.assertIn("::error::", out.getvalue())


class StripUvOptionsTest(unittest.TestCase):
    def test_removes_the_options_tables_only(self):
        out = dc.strip_uv_options(UV_LOCK)
        self.assertNotIn("[options", out)
        self.assertNotIn("exclude-newer", out)
        parsed, original = tomllib.loads(out), tomllib.loads(UV_LOCK)
        self.assertNotIn("options", parsed)
        del original["options"]
        self.assertEqual(parsed, original)  # every other table is unchanged

    def test_other_options_are_kept(self):
        lock = UV_LOCK.replace("[options]\n", '[options]\nresolution-mode = "lowest-direct"\n')
        parsed = tomllib.loads(dc.strip_uv_options(lock))
        self.assertEqual(parsed["options"], {"resolution-mode": "lowest-direct"})

    def test_a_lockfile_without_options_is_unchanged(self):
        out = dc.strip_uv_options(UV_LOCK)
        self.assertEqual(dc.strip_uv_options(out), out)


if __name__ == "__main__":
    unittest.main()
