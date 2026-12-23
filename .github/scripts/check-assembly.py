# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Check a pre-synthesized cloud assembly (cdk.out) from a pull request before a credentialed job deploys it.

The deploy job runs `cdk deploy --app cdk.out` with AWS credentials and never runs PR code, but the CDK CLI
publishes the assembly's assets, and an asset manifest can ask it to run commands. So this refuses:
  - anything but exactly one stack, named as expected, and no nested assemblies;
  - file or image assets with an `executable` source (cdk-assets would run that command with the credentials);
  - Docker build options that reach the runner: build secrets, SSH, a network mode, cache import/export, outputs;
  - asset paths that are absolute or leave the assembly directory, and symbolic links that point outside it.
Docker `RUN` steps still execute PR-authored code, inside the build container, which gets no credentials.

usage: check-assembly.py --assembly DIR --stack NAME
exit:  0 ok; 1 refused; 2 usage
"""

import argparse
import json
import pathlib
import sys

STACK_TYPE = "aws:cloudformation:stack"
ALLOWED_ARTIFACT_TYPES = {STACK_TYPE, "cdk:asset-manifest", "cdk:tree", "cdk:feature-flag-report"}
FILE_SOURCE_KEYS = {"path", "packaging"}
IMAGE_SOURCE_KEYS = {"directory", "dockerFile", "dockerBuildArgs", "dockerBuildTarget", "platform", "cacheDisabled"}


def _inside(root: pathlib.Path, rel: str) -> bool:
    if not isinstance(rel, str) or not rel or pathlib.PurePath(rel).is_absolute():
        return False
    return (root / rel).resolve().is_relative_to(root.resolve())


def check(assembly: pathlib.Path, stack: str) -> list[str]:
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
    args = ap.parse_args(argv)
    try:
        problems = check(args.assembly, args.stack)
    except (OSError, ValueError, AttributeError) as e:
        problems = [f"cannot read the assembly: {e}"]
    for p in problems:
        print(f"check-assembly: {p}", file=sys.stderr)
    if problems:
        return 1
    print(f"check-assembly: {args.assembly} holds only {args.stack} and no asset runs a command")
    return 0


if __name__ == "__main__":
    sys.exit(main())
