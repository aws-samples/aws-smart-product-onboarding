# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Print `passed=N` and `failed=N` (GITHUB_OUTPUT lines) from a pytest JUnit XML report.

Sums every <testsuite>, whether or not a <testsuites> wrapper is present. failed counts failures and errors;
skipped tests are neither. A missing or unreadable report prints nothing, so the outputs stay empty ("did not run").

usage: junit-counts.py REPORT.xml
"""

import sys
import xml.etree.ElementTree as ET


def counts(path: str) -> dict | None:
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return None
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    if not suites:
        return None
    total = failed = skipped = 0
    for s in suites:
        total += int(s.get("tests", 0))
        failed += int(s.get("failures", 0)) + int(s.get("errors", 0))
        skipped += int(s.get("skipped", 0))
    return {"passed": total - failed - skipped, "failed": failed}


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    c = counts(argv[0]) if argv else None
    if c is not None:
        print(f"passed={c['passed']}\nfailed={c['failed']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
