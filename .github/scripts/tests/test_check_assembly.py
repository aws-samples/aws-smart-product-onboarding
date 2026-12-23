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


def role(principal):
    return {
        "Type": "AWS::IAM::Role",
        "Properties": {
            "AssumeRolePolicyDocument": {
                "Statement": [{"Action": "sts:AssumeRole", "Effect": "Allow", "Principal": principal}]
            }
        },
    }


# The shapes CDK synthesizes: a service principal, and the stack's own account root via Fn::Join.
OWN_ACCOUNT_ROOT = {"Fn::Join": ["", ["arn:", {"Ref": "AWS::Partition"}, ":iam::", {"Ref": "AWS::AccountId"}, ":root"]]}
PLAIN_RESOURCES = {
    "Fn": {"Type": "AWS::Lambda::Function"},
    "FnRole": role({"Service": "lambda.amazonaws.com"}),
    "AdminRole": role({"AWS": OWN_ACCOUNT_ROOT}),
    "SubRole": role({"AWS": {"Fn::Sub": "arn:${AWS::Partition}:iam::${AWS::AccountId}:root"}}),
    "PeerRole": role({"AWS": {"Fn::GetAtt": ["FnRole", "Arn"]}}),
}


def write_assembly(root: pathlib.Path, files=None, images=None, artifacts=None, resources=None):
    """A minimal assembly shaped like `cdk synth` output: one stack, one asset manifest, a tree."""
    template = {"Resources": PLAIN_RESOURCES if resources is None else resources}
    (root / f"{STACK}.template.json").write_text(json.dumps(template))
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

    def test_refused_resource_types(self):
        for kind in ("AWS::IAM::User", "AWS::IAM::AccessKey", "AWS::IAM::OIDCProvider", "AWS::CloudFormation::Stack"):
            with self.subTest(kind=kind):
                self.fresh()
                p = self.problems(resources={**PLAIN_RESOURCES, "Bad": {"Type": kind}})
                self.assertEqual(p, [f"template: Bad: resource type {kind} is not allowed"])

    def test_trust_in_another_account_is_refused(self):
        other = "111111111111"
        cases = {
            "literal arn": f"arn:aws:iam::{other}:root",
            "bare id": other,
            "join": {"Fn::Join": ["", ["arn:", {"Ref": "AWS::Partition"}, f":iam::{other}:root"]]},
            "sub": {"Fn::Sub": f"arn:${{AWS::Partition}}:iam::{other}:root"},
            "list": [OWN_ACCOUNT_ROOT, f"arn:aws:iam::{other}:role/x"],
            "any": "*",
        }
        for label, principal in cases.items():
            with self.subTest(label):
                self.fresh()
                p = self.problems(resources={**PLAIN_RESOURCES, "Bad": role({"AWS": principal})})
                self.assertTrue(p and all(m.startswith("template: Bad: trust policy") for m in p), p)

    def test_trust_through_a_parameter_cannot_be_checked(self):
        for principal in ({"Ref": "TrustedAccount"}, {"Fn::Sub": "arn:aws:iam::${TrustedAccount}:root"}):
            with self.subTest(principal=principal):
                self.fresh()
                p = self.problems(resources={**PLAIN_RESOURCES, "Bad": role({"AWS": principal})})
                self.assertTrue(any("cannot be checked" in m for m in p), p)

    def test_bare_star_principal_is_refused(self):
        p = self.problems(resources={**PLAIN_RESOURCES, "Bad": role("*")})
        self.assertEqual(p, ["template: Bad: trust policy allows principal '*'"])

    def test_target_account_literal_is_allowed_only_when_named(self):
        target = "555555555555"
        write_assembly(self.root, resources={**PLAIN_RESOURCES, "R": role({"AWS": f"arn:aws:iam::{target}:root"})})
        self.assertEqual(check_assembly.check(self.root, STACK, account=target), [])
        self.assertTrue(check_assembly.check(self.root, STACK))  # no --account: any literal account is refused

    def test_mutations_template_checks_are_load_bearing(self):
        src = (SCRIPTS / "check-assembly.py").read_text()

        def mutant(old, new):
            assert src.count(old) == 1, f"mutation anchor {old!r} occurs {src.count(old)} times"
            mod = type(sys)("mutant_check_assembly")
            exec(compile(src.replace(old, new), "check-assembly.py", "exec"), mod.__dict__)  # noqa: S102 - mutation test
            return mod

        bad_user = {**PLAIN_RESOURCES, "Bad": {"Type": "AWS::IAM::User"}}
        bad_trust = {**PLAIN_RESOURCES, "Bad": role({"AWS": "arn:aws:iam::111111111111:root"})}
        for (old, new), resources in (
            (("        if kind in REFUSED_RESOURCE_TYPES:", "        if False:"), bad_user),
            (
                ('return [f"AWS principal names account {a}"', 'return [] and [f"AWS principal names account {a}"'),
                bad_trust,
            ),
            (("problems += check_template(", "[] and check_template("), bad_user),
        ):
            with self.subTest(old=old):
                self.fresh()
                write_assembly(self.root, resources=resources)
                self.assertTrue(check_assembly.check(self.root, STACK), "positive control: the original refuses")
                self.assertEqual(mutant(old, new).check(self.root, STACK), [], f"mutant {old!r} still refused")

    def test_unreadable_assembly_is_refused(self):
        self.assertEqual(check_assembly.main(["--assembly", str(self.root / "missing"), "--stack", STACK]), 1)


if __name__ == "__main__":
    unittest.main()
