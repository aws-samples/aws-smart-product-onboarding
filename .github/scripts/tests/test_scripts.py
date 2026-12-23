# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""Tests for gate.py, env-name.sh and reap.py. Run: python3 -m unittest discover -s .github/scripts/tests"""

import datetime as dt
import io
import json
import os
import pathlib
import subprocess
import sys
import types
import unittest
import urllib.error

SCRIPTS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import capacity  # noqa: E402
import gate  # noqa: E402
import reap  # noqa: E402

REPO = "aws-samples/aws-smart-product-onboarding"
SHA = "0123456789abcdef0123456789abcdef01234567"
NOW = dt.datetime(2026, 12, 22, tzinfo=dt.timezone.utc)


def mutant(module_file: str, old: str, new: str) -> types.ModuleType:
    """Load a copy of a script with one edit. The anchor must occur exactly once, or the mutation proves nothing."""
    src = (SCRIPTS / module_file).read_text()
    assert src.count(old) == 1, f"mutation anchor {old!r} occurs {src.count(old)} times in {module_file}"
    mod = types.ModuleType("mutant_" + module_file.removesuffix(".py"))
    mod.__file__ = str(SCRIPTS / module_file)
    exec(compile(src.replace(old, new), module_file, "exec"), mod.__dict__)
    return mod


# ---- gate ---------------------------------------------------------------------------------------------------------

def make_get(user="maintainer", utype="User", head_repo=REPO, permission="write", state="open", head=SHA, lookup_error=None):
    def get(path):
        if path.endswith("/permission"):
            if lookup_error:
                raise urllib.error.HTTPError(path, lookup_error, "err", {}, io.BytesIO())
            return {"permission": permission}
        return {"state": state, "user": {"login": user, "type": utype},
                "head": {"sha": head, "repo": {"full_name": head_repo} if head_repo else None}}
    return get


class GateTests(unittest.TestCase):
    def decide(self, mod=gate, sha=SHA, **kw):
        return mod.decide(REPO, "12", sha, get=make_get(**kw))

    def test_same_repo_writer_is_trusted(self):  # positive control
        out = self.decide()
        self.assertEqual(out["trusted"], "true")
        self.assertEqual(out["environment"], "branch-env-auto")
        self.assertEqual(out["head_sha"], SHA)

    def test_render_outputs(self):
        self.assertEqual(gate.render(self.decide()), ["trusted=true", "environment=branch-env-auto", f"head_sha={SHA}", "pr=12",
                         "reason=same-repository PR by a user with write or admin permission"])
        self.assertIn("trusted=false", gate.render(self.decide(head_repo="x/y")))
        for kw in (dict(head_repo="x/y"), dict(user="d[bot]", utype="Bot"), dict(permission="read"), dict(lookup_error=500)):
            self.assertNotIn("unknown", gate.render(self.decide(**kw))[-1])

    def test_admin_is_trusted(self):
        self.assertEqual(self.decide(permission="admin")["trusted"], "true")

    def test_untrusted_cases(self):
        for label, kw in {
            "fork": dict(head_repo="someone/fork"),
            "deleted fork": dict(head_repo=None),
            "read permission": dict(permission="read"),
            "triage permission": dict(permission="triage"),
            "none permission": dict(permission="none"),
            "dependabot": dict(user="dependabot[bot]", utype="Bot", permission="write"),
            "lookup 404 fails closed": dict(lookup_error=404),
        }.items():
            with self.subTest(label):
                out = self.decide(**kw)
                self.assertEqual(out["trusted"], "false")
                self.assertEqual(out["environment"], "branch-env-approval")

    def test_refusals(self):
        for label, kw in {"stale head": dict(head="f" * 40), "closed": dict(state="closed")}.items():
            with self.subTest(label), self.assertRaises(ValueError):
                self.decide(**kw)
        for sha in ["abc1234", SHA.upper(), SHA + "0", "", "main"]:
            with self.subTest(sha), self.assertRaises(ValueError):
                self.decide(sha=sha)
        for n in ["0", "-1", "1a", "", "12345678", "1;rm"]:
            with self.subTest(n), self.assertRaises(ValueError):
                gate.decide(REPO, n, SHA, get=make_get())

    def test_mutations_each_guard_is_load_bearing(self):
        cases = {
            "fork check": ("same_repo = (", "same_repo = True or ("),
            "permission check": ("if permission not in ALLOWED_PERMISSIONS:", "if False:"),
            "bot check": ("elif is_bot:", "elif False:"),
            "fail closed on lookup error": ("reason = \"permission lookup for the author failed\"  # fail closed", "permission = 'write'"),
            "sha pin": ("if head != sha:", "if False:"),
            "open check": ('if pr.get("state") != "open":', "if False:"),
        }
        scenario = {
            "fork check": dict(head_repo="someone/fork"),
            "permission check": dict(permission="read"),
            "bot check": dict(user="dependabot[bot]", utype="Bot"),
            "fail closed on lookup error": dict(lookup_error=500),
            "sha pin": dict(head="f" * 40),
            "open check": dict(state="closed"),
        }
        for name, (old, new) in cases.items():
            with self.subTest(name):
                m = mutant("gate.py", old, new)
                try:
                    out = self.decide(mod=m, **scenario[name])
                except ValueError:
                    self.fail(f"mutant '{name}' was still refused")
                self.assertEqual(out["trusted"], "true", f"mutant '{name}' should wrongly trust or accept")


# ---- env-name -----------------------------------------------------------------------------------------------------

class EnvNameTests(unittest.TestCase):
    def run_sh(self, *args):
        return subprocess.run([str(SCRIPTS / "env-name.sh"), *args], capture_output=True, text=True)

    def test_names(self):
        self.assertEqual(self.run_sh("pr", "123").stdout, "pr-123\n")
        self.assertEqual(self.run_sh("stack", "pr", "123").stdout, "pr-123-smart-product-onboarding\n")

    def test_stack_name_matches_reaper_pattern(self):
        self.assertRegex(self.run_sh("stack", "pr", "9999999").stdout.strip(), reap.STACK_RE)

    def test_rejects_bad_numbers(self):
        for bad in ["", "0", "01", "abc", "1 2", "12345678", "1;id", "-5"]:
            with self.subTest(bad):
                r = self.run_sh("pr", bad)
                self.assertEqual(r.returncode, 2)
                self.assertEqual(r.stdout, "")


# ---- reap ---------------------------------------------------------------------------------------------------------

def stack(name, env=None, pr=None, age_days=1, prefix=None, repo=REPO):
    given = {"cicd:env": env, "cicd:pr": pr, "cicd:repo": repo if env else None}
    tags = [{"Key": k, "Value": v} for k, v in given.items() if v]
    outs = [{"OutputKey": "SSMParameterPrefix", "OutputValue": prefix}] if prefix else []
    return {"StackName": name, "Tags": tags, "Outputs": outs, "CreationTime": (NOW - dt.timedelta(days=age_days)).isoformat()}


def pr_stack(n, **kw):
    return stack(f"pr-{n}-smart-product-onboarding", env=f"pr-{n}", pr=str(n), prefix=f"/ProductCategorization/pr-{n}-", **kw)


# The demo and shared stacks carry cicd:env=pr-7 on purpose (a tagging mistake) and are old: only the name guard saves them.
DEMO = stack("smart-product-onboarding", env="pr-7", pr="7", age_days=400, prefix="/ProductCategorization/")
SHARED = stack("smart-product-onboarding-shared-data", env="pr-7", pr="7", age_days=400)
LOOKALIKE = stack("pr-7-smart-product-onboarding-extra", env="pr-7", pr="7", age_days=400)


class FakeAws:
    def __init__(self, stacks, fail_wait=False):
        self.stacks, self.calls, self.fail_wait = stacks, [], fail_wait

    def __call__(self, *args):
        self.calls.append(args)
        if args[:2] == ("cloudformation", "describe-stacks"):
            if "--stack-name" in args:  # like the CLI: one stack, or a ValidationError when it does not exist
                name = args[args.index("--stack-name") + 1]
                found = [s for s in self.stacks if s["StackName"] == name]
                if not found:
                    raise subprocess.CalledProcessError(
                        254, "aws", stderr=f"An error occurred (ValidationError): Stack with id {name} does not exist"
                    )
                return {"Stacks": found}
            return {"Stacks": self.stacks}
        if args[:2] == ("cloudformation", "wait") and self.fail_wait:
            raise subprocess.CalledProcessError(255, "aws", stderr="Waiter failed")
        return {}

    @property
    def mutating(self):
        return [c for c in self.calls if c[:2] != ("cloudformation", "describe-stacks")]


class ReapBase:
    def go(self, stacks, open_prs, argv=(), mod=reap, env=None, **kw):
        aws, logs = FakeAws(stacks, **kw), []
        old = {k: os.environ.pop(k, None) for k in ("REAP_ARMED", "REAP_MAX")}
        os.environ.update(env or {})
        try:
            rc = mod.main(["--repo", REPO, *argv], aws=aws, prs=lambda r: set(open_prs), now=NOW, log=logs.append)
        finally:
            for k in old:
                os.environ.pop(k, None)
                if old[k] is not None:
                    os.environ[k] = old[k]
        return rc, aws, "\n".join(logs)



class ReapTests(ReapBase, unittest.TestCase):
    def test_plan_only_by_default_deletes_nothing(self):
        rc, aws, log = self.go([pr_stack(1)], open_prs=[])
        self.assertEqual(rc, 0)
        self.assertEqual(aws.mutating, [])
        self.assertIn("would delete pr-1-smart-product-onboarding", log)

    def test_armed_deletes_closed_pr_stack_and_parameter_only(self):  # positive control with the demo present
        stacks = [DEMO, SHARED, LOOKALIKE, pr_stack(1), pr_stack(2)]
        rc, aws, _ = self.go(stacks, open_prs=[2], argv=["--armed"])
        self.assertEqual(rc, 0)
        self.assertEqual(aws.mutating, [
            ("cloudformation", "delete-stack", "--stack-name", "pr-1-smart-product-onboarding"),
            ("cloudformation", "wait", "stack-delete-complete", "--stack-name", "pr-1-smart-product-onboarding"),
            ("ssm", "delete-parameter", "--name", "/ProductCategorization/pr-1-/CategorizationConfig"),
        ])

    def test_env_var_arms_and_plan_only_flag_wins(self):
        _, aws, _ = self.go([pr_stack(1)], [], env={"REAP_ARMED": "1"})
        self.assertTrue(aws.mutating)
        _, aws, _ = self.go([pr_stack(1)], [], argv=["--plan-only"], env={"REAP_ARMED": "1"})
        self.assertEqual(aws.mutating, [])

    def test_ttl(self):
        old, young = pr_stack(1, age_days=15), pr_stack(2, age_days=13)
        _, aws, log = self.go([old, young], open_prs=[1, 2], argv=["--armed"])
        self.assertIn("older than 14 days", log)
        self.assertEqual(aws.mutating[0][3], "pr-1-smart-product-onboarding")
        self.assertEqual(len([c for c in aws.mutating if c[1] == "delete-stack"]), 1)

    def test_demo_and_shared_never_touched_even_when_all_prs_closed(self):
        _, aws, log = self.go([DEMO, SHARED, LOOKALIKE], open_prs=[], argv=["--armed"])
        self.assertEqual(aws.mutating, [])
        self.assertNotIn("smart-product-onboarding:", log)

    def test_round_trip_guard_refuses_and_fails_run(self):
        bad = [
            stack("pr-3-smart-product-onboarding", env="pr-3", pr="4"),
            stack("pr-5-smart-product-onboarding", env="pr-6", pr="5"),
            stack("pr-8-smart-product-onboarding"),  # untagged
        ]
        rc, aws, log = self.go(bad, open_prs=[], argv=["--armed"])
        self.assertEqual(rc, 1)
        self.assertEqual(aws.mutating, [])
        self.assertEqual(log.count("REFUSED"), 3)

    def test_round_trip_guard_refuses_another_repository(self):
        foreign = [
            stack("pr-3-smart-product-onboarding", env="pr-3", pr="3", repo="someone/fork"),
            stack("pr-4-smart-product-onboarding", env="pr-4", pr="4", repo=None),  # no cicd:repo tag
        ]
        rc, aws, log = self.go(foreign + [pr_stack(1)], open_prs=[], argv=["--armed"])
        self.assertEqual(rc, 1)
        self.assertEqual(log.count("REFUSED"), 2)
        self.assertIn("cicd:repo='someone/fork'", log)
        # positive control: this repository's closed env in the same run is still deleted
        self.assertEqual([c[3] for c in aws.mutating if c[1] == "delete-stack"], ["pr-1-smart-product-onboarding"])

    def test_max_guard_acts_on_nothing(self):
        stacks = [pr_stack(n) for n in range(1, 8)]
        rc, aws, log = self.go(stacks, open_prs=[], argv=["--armed"])
        self.assertEqual(rc, 1)
        self.assertEqual(aws.mutating, [])
        self.assertIn("REAP_MAX", log)
        rc, aws, _ = self.go(stacks, open_prs=[], argv=["--armed"], env={"REAP_MAX": "7"})
        self.assertEqual(rc, 0)
        self.assertEqual(len(aws.mutating), 21)

    def test_parameter_prefix_must_name_the_environment(self):
        for prefix in ["/ProductCategorization/", "/ProductCategorization/pr-12-", "", "pr-1/x/"]:
            with self.subTest(prefix):
                self.assertIsNone(reap.param_name(prefix, 1))
        self.assertEqual(reap.param_name("/ProductCategorization/pr-1-", 1), "/ProductCategorization/pr-1-/CategorizationConfig")

    def test_parameter_kept_when_stack_delete_fails(self):
        rc, aws, _ = self.go([pr_stack(1)], [], argv=["--armed"], fail_wait=True)
        self.assertEqual(rc, 1)
        self.assertFalse([c for c in aws.mutating if c[0] == "ssm"])

    def test_mutations_each_guard_is_load_bearing(self):
        def broke(mod_edit, stacks, open_prs, argv=("--armed",), env=None, check=None):
            m = mutant("reap.py", *mod_edit)
            _, aws, _ = self.go(stacks, open_prs, argv=list(argv), mod=m, env=env)
            self.assertTrue(check(aws), f"mutant {mod_edit[0]!r} did not break the guard")

        # name guard: a looser pattern plus a stack whose tags happen to agree must now be deleted
        m = mutant("reap.py", 'STACK_RE = re.compile(r"^pr-([0-9]+)-smart-product-onboarding$")',
                   'STACK_RE = re.compile(r"^pr-([0-9]+)-smart-product-onboarding.*$")')
        _, aws, _ = self.go([LOOKALIKE], [], argv=["--armed"], mod=m)
        self.assertTrue(aws.mutating, "mutant without the anchored name pattern should delete the lookalike")
        guard = 'if tags.get(TAG_ENV) != f"pr-{n}" or tags.get(TAG_PR) != str(n):'
        broke((guard, "if False:"),
              [stack("pr-3-smart-product-onboarding", env="pr-3", pr="4")], [], check=lambda a: bool(a.mutating))
        broke((guard, 'if tags.get(TAG_ENV) != f"pr-{n}":'),
              [stack("pr-3-smart-product-onboarding", env="pr-3", pr="4")], [], check=lambda a: bool(a.mutating))
        broke((guard, "if tags.get(TAG_PR) != str(n):"),
              [stack("pr-5-smart-product-onboarding", env="pr-6", pr="5")], [], check=lambda a: bool(a.mutating))
        # repo guard: without it a stack another repository deployed into the account is reaped
        broke(("if tags.get(TAG_REPO) != repo:", "if False:"),
              [stack("pr-3-smart-product-onboarding", env="pr-3", pr="3", repo="someone/fork")], [],
              check=lambda a: bool(a.mutating))
        broke(('TAG_REPO, TAG_ENV, TAG_PR = "cicd:repo", "cicd:env", "cicd:pr"',
               'TAG_REPO, TAG_ENV, TAG_PR = "cicd:repository", "cicd:env", "cicd:pr"'),
              [pr_stack(1)], [], check=lambda a: not a.mutating)
        broke(("if len(reap) > limit:", "if False:"), [pr_stack(n) for n in range(1, 8)], [], check=lambda a: bool(a.mutating))
        broke(('armed = (args.armed or os.environ.get("REAP_ARMED") == "1") and not args.plan_only', "armed = True"),
              [pr_stack(1)], [], argv=(), check=lambda a: bool(a.mutating))
        broke(("elif now - created > dt.timedelta(days=ttl_days):", "elif False:"),
              [pr_stack(1, age_days=30)], [1], check=lambda a: not a.mutating)
        broke(("if n not in open_prs:", "if False:"), [pr_stack(1)], [], check=lambda a: not a.mutating)
        broke(("if not prefix.startswith(\"/\") or not re.search", "if False and re.search"),
              [stack("pr-1-smart-product-onboarding", env="pr-1", pr="1", prefix="/ProductCategorization/")], [],
              check=lambda a: ("ssm", "delete-parameter", "--name", "/ProductCategorization/CategorizationConfig") in a.mutating)
        # deleting the parameter before the stack finished would orphan an env that still reads it
        broke(('aws("cloudformation", "wait", "stack-delete-complete", "--stack-name", name)', "pass"),
              [pr_stack(1)], [], check=lambda a: not any(c[1] == "wait" for c in a.mutating))


class LateLogsAws(FakeAws):
    """A stack delete that fails while late access logs keep landing in the logs bucket.

    `late` logs arrive one per delete attempt: an attempt fails while the bucket holds any object.
    """

    def __init__(self, stacks, late=1, bucket="pr-1-smart-product-onboarding-logsbucket9c4d8843-abc", status="DELETE_FAILED"):
        super().__init__(stacks)
        self.bucket, self.status, self.late, self.objects = bucket, status, late, []

    def __call__(self, *args):
        self.calls.append(args)
        if args[:2] == ("cloudformation", "describe-stacks"):
            return {"Stacks": self.stacks}
        if args[:2] == ("cloudformation", "delete-stack") and self.late > 0:
            self.late -= 1
            self.objects.append({"Key": f"inputBucket-logs-{self.late}", "VersionId": f"v{self.late}"})
        if args[:2] == ("cloudformation", "wait") and self.objects:
            raise subprocess.CalledProcessError(255, "aws", stderr="Waiter StackDeleteComplete failed: DELETE_FAILED")
        if args[:2] == ("cloudformation", "describe-stack-resources"):
            return {"StackResources": [
                {"ResourceType": "AWS::S3::Bucket", "ResourceStatus": self.status, "PhysicalResourceId": self.bucket},
                {"ResourceType": "AWS::Lambda::Function", "ResourceStatus": "DELETE_FAILED", "PhysicalResourceId": "x"},
            ]}
        if args[:2] == ("s3api", "list-object-versions"):
            return {"Versions": list(self.objects)}
        if args[:2] == ("s3api", "delete-objects"):
            gone = {o["VersionId"] for o in json.loads(args[args.index("--delete") + 1])["Objects"]}
            self.objects = [o for o in self.objects if o["VersionId"] not in gone]
        return {}


class LateAccessLogTests(unittest.TestCase):
    def run_reap(self, aws, mod=reap):
        sleeps, logs = [], []
        rc = mod.main(["--repo", REPO, "--armed", "--pr", "1"], aws=aws, prs=lambda r: set(), now=NOW,
                      log=logs.append, sleep=sleeps.append)
        return rc, sleeps, "\n".join(logs)

    def test_late_log_is_emptied_and_the_delete_finishes_on_the_first_run(self):
        aws = LateLogsAws([pr_stack(1)], late=2)  # two attempts each meet a fresh late log
        rc, sleeps, log = self.run_reap(aws)
        self.assertEqual(rc, 0, log)
        self.assertEqual(len([c for c in aws.calls if c[1] == "delete-stack"]), 3)
        self.assertEqual(sleeps, [reap.SETTLE_SECONDS, reap.SETTLE_SECONDS])  # waits for delivery before emptying
        self.assertEqual(aws.objects, [])
        self.assertIn("deleted parameter", log)

    def test_clean_delete_does_not_wait(self):
        rc, sleeps, _ = self.run_reap(LateLogsAws([pr_stack(1)], late=0))
        self.assertEqual((rc, sleeps), (0, []))

    def test_gives_up_after_the_attempt_limit(self):
        aws = LateLogsAws([pr_stack(1)], late=99)
        rc, _, log = self.run_reap(aws)
        self.assertEqual(rc, 1)
        self.assertEqual(len([c for c in aws.calls if c[1] == "delete-stack"]), reap.DELETE_ATTEMPTS)
        self.assertFalse([c for c in aws.calls if c[0] == "ssm"], "parameter kept while the stack still exists")

    def test_never_empties_a_bucket_outside_the_stack(self):
        for bucket in ("smart-product-onboarding-logsbucket-demo", "pr-12-smart-product-onboarding-logsbucket", "x"):
            with self.subTest(bucket=bucket):
                aws = LateLogsAws([pr_stack(1)], late=1, bucket=bucket)
                rc, _, _ = self.run_reap(aws)
                self.assertEqual(rc, 1)
                self.assertFalse([c for c in aws.calls if c[0] == "s3api"])

    def test_bucket_names_truncated_by_cloudformation_qualify(self):
        # the real pr-175 bucket names: CloudFormation shortens the stack name to fit the logical id
        for bucket in ("pr-1-smart-product-onbo-configurationbucket6fcac-jptmqhwsebby",
                       "pr-1-smart-product-onboardin-inputbucket7b6df88a-trnj9xk505kd"):
            with self.subTest(bucket=bucket):
                aws = LateLogsAws([pr_stack(1)], late=1, bucket=bucket)
                rc, _, log = self.run_reap(aws)
                self.assertEqual(rc, 0, log)
                self.assertTrue([c for c in aws.calls if c[1] == "delete-objects"])

    def test_only_buckets_that_failed_to_delete(self):
        aws = LateLogsAws([pr_stack(1)], late=1, status="DELETE_COMPLETE")
        rc, _, _ = self.run_reap(aws)
        self.assertEqual(rc, 1)
        self.assertFalse([c for c in aws.calls if c[0] == "s3api"])

    def test_mutations(self):
        # without the retry loop the first late log fails the run again
        m = mutant("reap.py", "for attempt in range(1, DELETE_ATTEMPTS + 1):", "for attempt in range(1, 2):")
        self.assertEqual(self.run_reap(LateLogsAws([pr_stack(1)], late=1), mod=m)[0], 1)
        # without the name guard a bucket of another stack would be emptied
        m = mutant("reap.py", 'and (r.get("PhysicalResourceId") or "").startswith(prefix)', "")
        aws = LateLogsAws([pr_stack(1)], late=1, bucket="smart-product-onboarding-logsbucket-demo")
        self.run_reap(aws, mod=m)
        self.assertTrue([c for c in aws.calls if c[0] == "s3api"], "mutant should reach the demo bucket")
        # without waiting, emptying races the remaining deliveries
        m = mutant("reap.py", "            sleep(SETTLE_SECONDS)\n", "")
        self.assertEqual(self.run_reap(LateLogsAws([pr_stack(1)], late=1), mod=m)[1], [])


class SinglePrAndCapacityTests(ReapBase, unittest.TestCase):
    def test_pr_flag_reaps_only_that_closed_pr(self):
        rc, aws, _ = self.go([DEMO, pr_stack(1), pr_stack(2)], open_prs=[], argv=["--armed", "--pr", "2"])
        self.assertEqual(rc, 0)
        self.assertEqual([c[3] for c in aws.mutating if c[1] == "delete-stack"], ["pr-2-smart-product-onboarding"])

    def test_pr_flag_is_plan_only_unless_armed_and_keeps_open_pr(self):
        _, aws, _ = self.go([pr_stack(2)], open_prs=[], argv=["--pr", "2"])
        self.assertEqual(aws.mutating, [])
        _, aws, _ = self.go([pr_stack(2)], open_prs=[2], argv=["--armed", "--pr", "2"])
        self.assertEqual(aws.mutating, [])

    def test_pr_flag_keeps_tag_guard_and_unknown_pr(self):
        rc, aws, _ = self.go([stack("pr-3-smart-product-onboarding", env="pr-3", pr="4")], [], argv=["--armed", "--pr", "3"])
        self.assertEqual((rc, aws.mutating), (1, []))
        rc, aws, log = self.go([DEMO], [], argv=["--armed", "--pr", "7"])
        self.assertEqual((rc, aws.mutating), (0, []))

    def test_pr_flag_mutation(self):
        m = mutant("reap.py", 'stacks = [s for s in describe_stack(name, aws) if s["StackName"] == name]',
                   "stacks = list_stacks(aws)")
        _, aws, _ = self.go([pr_stack(1), pr_stack(2)], [], argv=["--armed", "--pr", "2"], mod=m)
        self.assertEqual(len([c for c in aws.mutating if c[1] == "delete-stack"]), 2)

    def test_pr_flag_for_a_pr_without_an_environment_is_a_green_no_op(self):
        # PR #172's own close notice: no pr-172 stack, and listing every stack is not needed (or allowed)
        rc, aws, log = self.go([DEMO, pr_stack(1)], [], argv=["--armed", "--pr", "172"])
        self.assertEqual((rc, aws.mutating), (0, []))
        self.assertIn("no stack for PR 172", log)
        self.assertEqual([c for c in aws.calls if c[:2] == ("cloudformation", "describe-stacks")],
                         [("cloudformation", "describe-stacks", "--stack-name", "pr-172-smart-product-onboarding")])

    def test_pr_flag_other_describe_errors_still_fail(self):
        def denied(*args):
            raise subprocess.CalledProcessError(254, "aws", stderr="An error occurred (AccessDenied)")
        with self.assertRaises(subprocess.CalledProcessError):
            reap.main(["--repo", REPO, "--armed", "--pr", "3"], aws=denied, prs=lambda r: set(), now=NOW, log=print)

    def test_run_aws_prints_masked_stderr(self):
        fake = types.SimpleNamespace(
            returncode=254, stdout="",
            stderr="User: arn:aws:sts::123456789012:assumed-role/R/s is not authorized on account 123456789012",
        )
        err = io.StringIO()
        old_run, old_err = reap.subprocess.run, sys.stderr
        reap.subprocess.run, sys.stderr = (lambda *a, **k: fake), err
        try:
            with self.assertRaises(subprocess.CalledProcessError):
                reap.run_aws("cloudformation", "describe-stacks")
        finally:
            reap.subprocess.run, sys.stderr = old_run, old_err
        out = err.getvalue()
        self.assertIn("not authorized", out)  # positive control: the CLI's message is shown
        self.assertNotIn("123456789012", out)
        self.assertNotIn("arn:aws:sts", out)

    # Correctly tagged neighbours for the capacity count: the demo, and another repository's branch env.
    CAP_DEMO = stack("smart-product-onboarding", env="demo")
    OTHER_APP = stack("pr-3-other-app", env="pr-3", pr="3", repo="someone/other-app")

    def test_capacity(self):
        full = [pr_stack(n) for n in range(1, 21)]
        self.assertEqual(capacity.check(full + [self.CAP_DEMO], 99)["allowed"], "false")
        self.assertEqual(capacity.check(full + [self.CAP_DEMO], 5)["allowed"], "true")  # update of an existing env
        self.assertEqual(capacity.check(full[:19] + [self.CAP_DEMO, stack("x")], 99),
                         {"count": "19", "exists": "false", "allowed": "true", "max": "20"})
        self.assertEqual(capacity.main(["--pr", "99"], aws=FakeAws(full)), 1)
        self.assertEqual(capacity.main(["--pr", "99"], aws=FakeAws(full[:19])), 0)

    def test_capacity_counts_other_repositories(self):
        # the cap protects account-wide quotas, so another repository's branch env takes a slot too
        self.assertEqual(capacity.check([pr_stack(n) for n in range(1, 20)] + [self.OTHER_APP], 99)["allowed"], "false")

    def test_capacity_mutations(self):
        full = [pr_stack(n) for n in range(1, 21)]
        m = mutant("capacity.py", "allowed = exists or len(envs) < max_envs", "allowed = True")
        self.assertEqual(m.check(full, 99)["allowed"], "true")
        m = mutant("capacity.py", "allowed = exists or len(envs) < max_envs", "allowed = len(envs) < max_envs")
        self.assertEqual(m.check(full, 5)["allowed"], "false")
        # narrowing the count to this app's stack names would let other repositories' envs exceed the quota
        m = mutant("capacity.py", "if reap._tags(s)", "if reap.STACK_RE.match(s[\"StackName\"]) and reap._tags(s)")
        self.assertEqual(m.check([pr_stack(n) for n in range(1, 20)] + [self.OTHER_APP], 99)["allowed"], "true")


if __name__ == "__main__":
    unittest.main()
