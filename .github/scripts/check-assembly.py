# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Check a pre-synthesized cloud assembly (cdk.out) from a pull request before a credentialed job deploys it.

The deploy job runs `cdk deploy --app cdk.out` with AWS credentials and never runs PR code, but the CDK CLI
publishes the assembly's assets, and an asset manifest can ask it to run commands. So this refuses:
  - anything but exactly one stack, named as expected, and no nested assemblies;
  - file or image assets with an `executable` source (cdk-assets would run that command with the credentials);
  - Docker build options that reach the runner: build secrets, SSH, a network mode, cache import/export, outputs;
  - asset paths that are absolute or leave the assembly directory, and symbolic links that point outside it;
  - in the stack template, long-lived credentials and new identity providers (AWS::IAM::User,
    AWS::IAM::AccessKey, AWS::IAM::OIDCProvider), and nested stacks, which could hide those;
  - a role whose trust policy lets an AWS principal outside the target account assume it: an AWS principal must
    resolve to the stack's own account (AWS::AccountId, or a resource in the stack), or name --account when given.
Docker `RUN` steps still execute PR-authored code, inside the build container, which gets no credentials.

usage: check-assembly.py --assembly DIR --stack NAME [--account 12DIGITS]
exit:  0 ok; 1 refused; 2 usage
"""

import argparse
import json
import pathlib
import re
import sys

STACK_TYPE = "aws:cloudformation:stack"
ALLOWED_ARTIFACT_TYPES = {STACK_TYPE, "cdk:asset-manifest", "cdk:tree", "cdk:feature-flag-report"}
FILE_SOURCE_KEYS = {"path", "packaging"}
IMAGE_SOURCE_KEYS = {"directory", "dockerFile", "dockerBuildArgs", "dockerBuildTarget", "platform", "cacheDisabled"}
REFUSED_RESOURCE_TYPES = {
    "AWS::IAM::User",
    "AWS::IAM::AccessKey",
    "AWS::IAM::OIDCProvider",
    "AWS::CloudFormation::Stack",
}
ACCOUNT_RE = re.compile(r"(?<![0-9])[0-9]{12}(?![0-9])")


def _inside(root: pathlib.Path, rel: str) -> bool:
    if not isinstance(rel, str) or not rel or pathlib.PurePath(rel).is_absolute():
        return False
    return (root / rel).resolve().is_relative_to(root.resolve())


PSEUDO_PARAMETERS = {"AWS::AccountId", "AWS::Partition", "AWS::Region", "AWS::URLSuffix", "AWS::StackName"}


def _principal_problems(value, account: str | None, resources: set) -> list[str]:
    """Problems with one `Principal.AWS` value: it must resolve to the stack's own account.

    Allowed references are pseudo parameters and the stack's own resources. A template parameter could carry any
    account, so a reference to one cannot be checked and is refused.
    """
    known = PSEUDO_PARAMETERS | resources
    if isinstance(value, list):
        return [p for v in value for p in _principal_problems(v, account, resources)]
    if isinstance(value, str):
        if value == "*":
            return ["AWS principal '*' (any account)"]
        return [f"AWS principal names account {a}" for a in ACCOUNT_RE.findall(value) if a != account]
    if isinstance(value, dict) and len(value) == 1:
        ((fn, arg),) = value.items()
        if fn == "Ref" and arg in known:
            return []
        if fn == "Fn::GetAtt" and isinstance(arg, list) and arg and arg[0] in resources:
            return []
        if fn == "Fn::Sub" and isinstance(arg, str):
            unknown = [v for v in re.findall(r"\$\{([^}!]+)\}", arg) if v.split(".")[0] not in known]
            if not unknown:
                return _principal_problems(re.sub(r"\$\{[^}]+\}", "", arg), account, resources)
        if fn == "Fn::Join" and isinstance(arg, list) and len(arg) == 2 and isinstance(arg[1], list):
            return _principal_problems(arg[1], account, resources)
    return [f"AWS principal {json.dumps(value)[:80]} cannot be checked"]


def check_template(template: dict, account: str | None) -> list[str]:
    problems = []
    resources = set(template.get("Resources") or {})
    for rid, res in (template.get("Resources") or {}).items():
        kind = res.get("Type")
        if kind in REFUSED_RESOURCE_TYPES:
            problems.append(f"template: {rid}: resource type {kind} is not allowed")
        if kind != "AWS::IAM::Role":
            continue
        statements = (res.get("Properties", {}).get("AssumeRolePolicyDocument") or {}).get("Statement") or []
        for st in statements if isinstance(statements, list) else [statements]:
            principal = st.get("Principal") if isinstance(st, dict) else None
            if principal == "*":
                problems.append(f"template: {rid}: trust policy allows principal '*'")
            elif isinstance(principal, dict) and "AWS" in principal:
                found = _principal_problems(principal["AWS"], account, resources)
                problems += [f"template: {rid}: trust policy {p}" for p in found]
    return problems


def check(assembly: pathlib.Path, stack: str, account: str | None = None) -> list[str]:
    """Return the problems found; an empty list means the assembly may be deployed."""
    problems = []
    manifest = json.loads((assembly / "manifest.json").read_text())
    artifacts = manifest.get("artifacts", {})
    stacks = []
    for name, art in artifacts.items():
        kind = art.get("type")
        if kind not in ALLOWED_ARTIFACT_TYPES:
            problems.append(f"artifact {name}: type {kind!r} is not allowed")
            continue
        if kind == STACK_TYPE:
            stacks.append(art.get("properties", {}).get("stackName") or name)
            rel = art.get("properties", {}).get("templateFile", "")
            if not _inside(assembly, rel):
                problems.append(f"artifact {name}: template path {rel!r} is missing or leaves the assembly")
            else:
                problems += check_template(json.loads((assembly / rel).read_text()), account)
        elif kind == "cdk:asset-manifest":
            rel = art.get("properties", {}).get("file", "")
            if not _inside(assembly, rel):
                problems.append(f"artifact {name}: asset manifest path {rel!r} leaves the assembly")
            else:
                problems += check_assets(assembly, rel)
    if stacks != [stack]:
        problems.append(f"expected exactly the stack {stack!r}, found {stacks!r}")
    root = assembly.resolve()
    links = [
        str(p.relative_to(assembly))
        for p in assembly.rglob("*")
        if p.is_symlink() and not p.resolve().is_relative_to(root)
    ]
    if links:
        problems.append(f"symbolic links leave the assembly: {links[:5]}")
    return problems


def check_assets(assembly: pathlib.Path, rel: str) -> list[str]:
    problems = []
    assets = json.loads((assembly / rel).read_text())
    for kind, allowed, path_key in (
        ("files", FILE_SOURCE_KEYS, "path"),
        ("dockerImages", IMAGE_SOURCE_KEYS, "directory"),
    ):
        for asset_id, asset in assets.get(kind, {}).items():
            source = asset.get("source", {})
            extra = sorted(set(source) - allowed)
            if extra:
                problems.append(f"{rel}: {kind} {asset_id}: source keys {extra} are not allowed")
            where = source.get(path_key)
            if not _inside(assembly, where):
                problems.append(f"{rel}: {kind} {asset_id}: {path_key} {where!r} is missing or leaves the assembly")
            elif "dockerFile" in source and not _inside(assembly / where, source["dockerFile"]):
                problems.append(f"{rel}: {kind} {asset_id}: dockerFile {source['dockerFile']!r} leaves the assembly")
    return problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--assembly", type=pathlib.Path, required=True)
    ap.add_argument("--stack", required=True)
    ap.add_argument("--account", help="target account; a literal 12-digit ID in a trust principal must equal it")
    args = ap.parse_args(argv)
    try:
        problems = check(args.assembly, args.stack, args.account)
    except (OSError, ValueError, AttributeError) as e:
        problems = [f"cannot read the assembly: {e}"]
    for p in problems:
        print(f"check-assembly: {p}", file=sys.stderr)
    if problems:
        return 1
    print(
        f"check-assembly: {args.assembly} holds only {args.stack}, no asset runs a command, and no role trusts another account"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
