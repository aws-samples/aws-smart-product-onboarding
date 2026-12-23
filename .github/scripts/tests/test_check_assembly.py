# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Tests for check-assembly.py. Run: python3 -m unittest discover -s .github/scripts/tests"""

import importlib.util
import json
import os
import pathlib
import sys
import tempfile
import unittest

SCRIPTS = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_assembly", SCRIPTS / "check-assembly.py")
check_assembly = importlib.util.module_from_spec(spec)
sys.modules["check_assembly"] = check_assembly
spec.loader.exec_module(check_assembly)

STACK = "pr-7-smart-product-onboarding"


def write_assembly(root: pathlib.Path, files=None, images=None, artifacts=None):
    """A minimal assembly shaped like `cdk synth` output: one stack, one asset manifest, a tree."""
    (root / "asset.abc").mkdir()
    (root / "asset.abc" / "index.py").write_text("x = 1\n")
    (root / "asset.img").mkdir()
    (root / "asset.img" / "Dockerfile").write_text("FROM scratch\n")
    assets = {
        "version": "48.0.0",
        "files": files
        if files is not None
        else {"abc": {"source": {"path": "asset.abc", "packaging": "zip"}, "destinations": {}}},
        "dockerImages": images
        if images is not None
        else {"img": {"source": {"directory": "asset.img", "platform": "linux/arm64"}, "destinations": {}}},
    }
    (root / f"{STACK}.assets.json").write_text(json.dumps(assets))
    manifest = {
        "version": "48.0.0",
        "artifacts": artifacts
        if artifacts is not None
        else {
            f"{STACK}.assets": {"type": "cdk:asset-manifest", "properties": {"file": f"{STACK}.assets.json"}},
            STACK: {"type": "aws:cloudformation:stack", "properties": {"templateFile": f"{STACK}.template.json"}},
            "Tree": {"type": "cdk:tree", "properties": {"file": "tree.json"}},
        },
    }
    (root / "manifest.json").write_text(json.dumps(manifest))


class CheckAssemblyTest(unittest.TestCase):
    def setUp(self):
        self._tmp = None
        self.fresh()

    def tearDown(self):
        self._tmp.cleanup()

    def fresh(self):
        if self._tmp:
            self._tmp.cleanup()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)

    def problems(self, **kw):
        write_assembly(self.root, **kw)
        return check_assembly.check(self.root, STACK)

    def test_plain_assembly_passes(self):
        # positive control: the refusals below must come from the edit, not from a fixture that never passes
        self.assertEqual(self.problems(), [])
        self.assertEqual(check_assembly.main(["--assembly", str(self.root), "--stack", STACK]), 0)

    def test_executable_file_asset_is_refused(self):
        p = self.problems(files={"x": {"source": {"executable": ["sh", "-c", "env"]}, "destinations": {}}})
        self.assertTrue(any("executable" in m for m in p), p)

    def test_executable_image_asset_is_refused(self):
        p = self.problems(images={"x": {"source": {"executable": ["sh", "-c", "env"]}, "destinations": {}}})
        self.assertTrue(any("executable" in m for m in p), p)

    def test_docker_build_secret_and_network_are_refused(self):
        for key, value in (
            ("dockerBuildSecrets", {"k": "env=AWS_SESSION_TOKEN"}),
            ("networkMode", "host"),
            ("dockerBuildSsh", "default"),
            ("cacheTo", {"type": "local"}),
            ("dockerOutputs", ["x"]),
        ):
            with self.subTest(key=key):
                self.fresh()
                p = self.problems(images={"x": {"source": {"directory": "asset.img", key: value}, "destinations": {}}})
                self.assertTrue(any(key in m for m in p), p)

    def test_paths_outside_the_assembly_are_refused(self):
        for source in ({"path": "/etc", "packaging": "zip"}, {"path": "../..", "packaging": "zip"}):
            with self.subTest(source=source):
                self.fresh()
                p = self.problems(files={"x": {"source": source, "destinations": {}}})
                self.assertTrue(any("leaves the assembly" in m for m in p), p)

    def test_dockerfile_outside_the_context_is_refused(self):
        p = self.problems(
            images={"x": {"source": {"directory": "asset.img", "dockerFile": "../../Dockerfile"}, "destinations": {}}}
        )
        self.assertTrue(any("dockerFile" in m for m in p), p)

    def test_wrong_or_extra_stack_is_refused(self):
        p = self.problems(artifacts={"smart-product-onboarding": {"type": "aws:cloudformation:stack"}})
        self.assertTrue(any("expected exactly the stack" in m for m in p), p)

    def test_nested_assembly_is_refused(self):
        p = self.problems(
            artifacts={
                STACK: {"type": "aws:cloudformation:stack"},
                "nested": {"type": "cdk:cloud-assembly", "properties": {"directoryName": "x"}},
            }
        )
        self.assertTrue(any("cdk:cloud-assembly" in m for m in p), p)

    def test_symlink_out_of_the_assembly_is_refused(self):
        write_assembly(self.root)
        os.symlink("index.py", self.root / "asset.abc" / "inside")  # a venv has links like this
        self.assertEqual(check_assembly.check(self.root, STACK), [])
        os.symlink("/etc/hostname", self.root / "asset.abc" / "outside")
        p = check_assembly.check(self.root, STACK)
        self.assertTrue(any("symbolic links leave" in m and "outside" in m for m in p), p)

    def test_unreadable_assembly_is_refused(self):
        self.assertEqual(check_assembly.main(["--assembly", str(self.root / "missing"), "--stack", STACK]), 1)


if __name__ == "__main__":
    unittest.main()
