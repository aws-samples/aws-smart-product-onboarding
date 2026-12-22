#!/usr/bin/env bash
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
#
# The one place that derives a branch-environment name. Everything else reads names back from
# stack outputs (SsmPrefix, buckets, API URL) instead of deriving them again, because two
# derivations that drift apart leave an environment nobody can find or destroy.
#
# usage: env-name.sh pr <number>          -> pr-<number>     (the BRANCH value)
#        env-name.sh stack pr <number>    -> pr-<number>-smart-product-onboarding
set -euo pipefail

STACK_SUFFIX="smart-product-onboarding"

die() { echo "env-name: $*" >&2; exit 2; }

pr_name() {
  [[ "${1:-}" =~ ^[1-9][0-9]{0,6}$ ]] || die "PR number must be a positive integer of at most 7 digits, got '${1:-}'"
  echo "pr-$1"
}

case "${1:-}" in
  pr) pr_name "${2:-}" ;;
  stack) [ "${2:-}" = pr ] || die "usage: env-name.sh stack pr <number>"; echo "$(pr_name "${3:-}")-${STACK_SUFFIX}" ;;
  *) die "usage: env-name.sh pr <number> | stack pr <number>" ;;
esac
