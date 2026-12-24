# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Release-age cooldown settings for the weekly lockfile refresh (.github/workflows/weekly-deps.yml).

A new version is taken only once it is DAYS old, but a version already in a lockfile is always kept, even when it
is younger (a security update merged this week must not be undone). Both package managers need help with the
second part:
  - pnpm 12 fails the whole update when a locked entry is younger than minimumReleaseAge, so every locked
    name@version goes into minimumReleaseAgeExclude.
  - uv's --exclude-newer also applies to locked versions and would downgrade them, so a package whose locked
    version is younger than the cutoff gets --exclude-newer-package up to that version's upload time. That
    exemption covers the whole package, so uv-verify then fails the update if any version that was not locked
    before is younger than the cutoff.
uv records these options in uv.lock's [options] table; strip-uv-options removes them afterwards (and keeps any
other option), so the committed lockfile carries no cooldown setting for later `uv lock` runs to follow.

Reads lockfiles only (stdlib); runs no package code.

usage:
  deps-cooldown.py pnpm-config  --lock pnpm-lock.yaml --days N             prints a pnpm config.yaml
  deps-cooldown.py uv-args      --lock uv.lock --cutoff 2026-01-01T00:00:00Z  prints one uv argument per line
  deps-cooldown.py uv-verify    --lock uv.lock --before old.lock --cutoff T  exit 1 if a new version is too young
  deps-cooldown.py strip-uv-options --lock uv.lock                         rewrites the file in place
"""

import argparse
import datetime as dt
import json
import re
import sys
import tomllib

# a registry entry: name@<version>, optionally followed by a peer suffix "(...)". Git, file and URL sources have no
# release date and are skipped.
PNPM_KEY = re.compile(r"^  '?((?:@[^@/\s']+/)?[^@\s']+)@(\d[^:'\s(]*)")


def pnpm_config(lock_text: str, days: int) -> str:
    """config.yaml that sets the cooldown and exempts every name@version already in the lockfile."""
    entries, section = [], None
    for line in lock_text.splitlines():
        if line and not line[0].isspace():
            section = line.rstrip().rstrip(":")
            continue
        if section == "packages" and (m := PNPM_KEY.match(line)):
            entry = f"{m[1]}@{m[2]}"
            if entry not in entries:
                entries.append(entry)
    lines = [f"minimumReleaseAge: {days * 24 * 60}", "minimumReleaseAgeExclude:"]
    lines += [f"  - {json.dumps(e)}" for e in entries]  # JSON strings are valid YAML scalars
    return "\n".join(lines) + "\n"


def _parse_ts(value: str) -> dt.datetime:
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def uv_args(lock_text: str, cutoff: str) -> list[str]:
    """--exclude-newer-package for each locked package whose version was uploaded after the cutoff."""
    limit = _parse_ts(cutoff)
    newest: dict[str, dt.datetime] = {}
    for pkg in tomllib.loads(lock_text).get("package", []):
        dists = ([pkg["sdist"]] if "sdist" in pkg else []) + pkg.get("wheels", [])
        times = [_parse_ts(d["upload-time"]) for d in dists if "upload-time" in d]
        if times and max(times) > limit:
            name = pkg["name"]
            newest[name] = max(max(times), newest.get(name, limit))
    # one second past the newest file of the locked version, so that version stays a candidate
    return [
        f"--exclude-newer-package={name}={(ts + dt.timedelta(seconds=1)).strftime('%Y-%m-%dT%H:%M:%SZ')}"
        for name, ts in sorted(newest.items())
    ]


def _versions(lock_text: str) -> dict[tuple[str, str], list[dt.datetime]]:
    """(name, version) -> upload times of its files, for every registry package in a uv.lock."""
    out = {}
    for pkg in tomllib.loads(lock_text).get("package", []):
        dists = ([pkg["sdist"]] if "sdist" in pkg else []) + pkg.get("wheels", [])
        out[(pkg["name"], pkg.get("version", ""))] = [_parse_ts(d["upload-time"]) for d in dists if "upload-time" in d]
    return out


def uv_verify(lock_text: str, before_text: str, cutoff: str) -> list[str]:
    """Versions new in the lockfile whose first file was uploaded after the cutoff (should be none)."""
    limit, before = _parse_ts(cutoff), _versions(before_text)
    return [
        f"{name}=={version} (uploaded {min(times):%Y-%m-%dT%H:%M:%SZ})"
        for (name, version), times in sorted(_versions(lock_text).items())
        if (name, version) not in before and times and min(times) > limit
    ]


COOLDOWN_KEYS = ("exclude-newer", "exclude-newer-span")


def strip_uv_options(lock_text: str) -> str:
    """Remove the cooldown settings uv records in [options]; other options stay. An emptied [options] goes too."""
    out, table = [], None
    for line in lock_text.splitlines(keepends=True):
        if line.startswith("["):
            table = line.strip()
            if table == "[options.exclude-newer-package]":
                continue
        if table == "[options.exclude-newer-package]":
            continue
        if table == "[options]" and line.split("=")[0].strip() in COOLDOWN_KEYS:
            continue
        out.append(line)
    text = "".join(out)
    # an [options] header left with no keys, followed by a blank line
    return re.sub(r"^\[options\]\n(?:\n)+(?=\[|\Z)", "", text, flags=re.M)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["pnpm-config", "uv-args", "uv-verify", "strip-uv-options"])
    ap.add_argument("--lock", required=True)
    ap.add_argument("--before")
    ap.add_argument("--days", type=int)
    ap.add_argument("--cutoff")
    args = ap.parse_args(argv)
    with open(args.lock, encoding="utf-8") as f:
        text = f.read()
    if args.command == "uv-verify":
        if not args.cutoff or not args.before:
            ap.error("--cutoff and --before are required")
        with open(args.before, encoding="utf-8") as f:
            young = uv_verify(text, f.read(), args.cutoff)
        for item in young:
            print(f"::error::{args.lock}: {item} is younger than the cooldown")
        return 1 if young else 0
    if args.command == "pnpm-config":
        if not args.days or args.days < 1:
            ap.error("--days must be a positive integer")
        sys.stdout.write(pnpm_config(text, args.days))
    elif args.command == "uv-args":
        if not args.cutoff:
            ap.error("--cutoff is required")
        for arg in uv_args(text, args.cutoff):
            print(arg)
    else:
        with open(args.lock, "w", encoding="utf-8") as f:
            f.write(strip_uv_options(text))
    return 0


if __name__ == "__main__":
    sys.exit(main())
