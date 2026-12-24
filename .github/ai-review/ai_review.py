# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0
"""One AI review lane: a discovery pass, then an independent falsification pass, on Amazon Bedrock.

usage: ai_review.py --lane opus|gpt --data DIR --out DIR

Reads the data written by fetch_pr.py and writes result.json and comment.md to --out. The lane sees
the pull request, its own passes, its own last review of this pull request and the comments of
people who can push to the repository. It never reads another lane's output.
"""

import argparse
import json
import pathlib
import re
import secrets

HERE = pathlib.Path(__file__).parent
REGION = "us-west-2"
LANES = {
    "opus": {"name": "Claude Opus", "model": "global.anthropic.claude-opus-5-6"},
    "gpt": {"name": "GPT", "model": "global.openai.gpt-6.2-sol"},
}
ANCHORS = {
    "auth-on-route",
    "request-validation",
    "iam-least-privilege",
    "logical-id-stability",
    "secrets-log-hygiene",
    "broken-contract",
    "weakened-tests-ci",
    "defect",
}
MAX_OUTPUT_TOKENS = 16_000
USAGE_KEYS = ("inputTokens", "cacheReadInputTokens", "cacheWriteInputTokens", "outputTokens")
COMMENT_LIMIT = 60_000


# ---------- prompt assembly ----------


def untrusted(label: str, text: str, nonce: str, path: str = "") -> str:
    """Wrap text as delimited untrusted data. The nonce makes the closing tag impossible to forge."""
    tag = f"untrusted-{label}-{nonce}"
    attr = f" path={json.dumps(path)}" if path else ""
    return f"<{tag}{attr}>\n{text.replace(tag, '[removed]')}\n</{tag}>"


def code_context(data: pathlib.Path, nonce: str) -> str:
    meta = json.loads((data / "pr.json").read_text())
    parts = [untrusted("pr-title", meta["title"], nonce), untrusted("pr-description", meta["body"], nonce)]
    diff = (data / "diff.patch").read_text(errors="replace")
    if meta.get("diff_truncated"):
        diff += "\n[diff truncated]"
    parts.append(untrusted("diff", diff, nonce))
    for f in meta["files"]:
        if f["included"]:
            text = (data / "files" / f["path"]).read_text(errors="replace")
            parts.append(untrusted("file", text, nonce, path=f["path"]))
    left_out = [f"- {json.dumps(f['path'])} ({f['reason']})" for f in meta["files"] if not f["included"]]
    if left_out:
        parts.append("Changed files not shown in full:\n" + untrusted("file-list", "\n".join(left_out), nonce))
    return "\n\n".join(parts)


def memory_context(data: pathlib.Path, lane: str, nonce: str) -> str:
    """What earlier rounds left: this lane's last review, what changed since, and maintainers' comments.

    Returns "" when this lane has no earlier review, whatever else is on the pull request, so a
    lane's first review reads exactly as it did without memory.
    """
    path = data / "memory.json"
    if not path.exists():
        return ""
    memory = json.loads(path.read_text())
    earlier = memory.get("earlier_reviews", {}).get(lane)
    if not earlier or not re.fullmatch(r"[0-9a-f]{40}", earlier.get("head_sha", "")):
        return ""
    parts = [f"Your earlier review, of commit {earlier['head_sha']}:\n"
             + untrusted("earlier-review", earlier["text"], nonce)]
    since = memory.get("changes_since", {}).get(earlier["head_sha"], {})
    if since.get("status") == "same":
        parts.append("That is the commit under review now: no code has changed since your earlier review.")
    elif since.get("status") == "diff":
        if since.get("truncated"):
            intro, cut = "Changes from that commit to this head, cut short:", "\n[diff truncated]"
        else:
            intro, cut = "Changes from that commit to this head. A file that does not appear here is unchanged:", ""
        parts.append(intro + "\n" + untrusted("changes-since-earlier-review", since["diff"] + cut, nonce))
    else:
        parts.append("The changes since that commit are not available.")
    talk = memory.get("discussion", {})
    if talk.get("comments"):
        lines = []
        for c in talk["comments"]:
            # the path is the pull request author's choice, not the commenter's: quoted, so a file name
            # with a line break cannot pass itself off as another maintainer comment
            where = f" on {json.dumps(c['where'])}" if c.get("where") else ""
            lines.append(f"[{c['kind']} by {c['author']} at {c['at']}{where}]\n{c['body']}")
        note = f" ({talk['omitted']} older ones left out)" if talk.get("omitted") else ""
        parts.append(f"Comments by people who can push to this repository{note}:\n"
                     + untrusted("discussion", "\n\n".join(lines), nonce))
    return "\n\n".join(parts)


def prompt(stage: str, head_sha: str, context: str, candidates: str | None = None, nonce: str = "",
           memory: str = "") -> str:
    rubric = (HERE / "prompts" / "rubric.md").read_text()
    instructions = (HERE / "prompts" / f"{stage}.md").read_text()
    body = [instructions, rubric, f"Head SHA: {head_sha}", context]
    if memory:
        # discovery uses the earlier rounds to find candidates; only falsification gets the rules that drop them
        rules = "memory-discovery.md" if stage == "discovery" else "memory.md"
        body += [(HERE / "prompts" / rules).read_text(), memory]
    if candidates is not None:
        body.append("First-pass candidates:\n" + untrusted("candidates", candidates, nonce))
    return "\n\n".join(body)


# ---------- model calls ----------


def converse(client, model_id: str, text: str) -> tuple[str, dict]:
    resp = client.converse(
        modelId=model_id,
        messages=[{"role": "user", "content": [{"text": text}]}],
        inferenceConfig={"maxTokens": MAX_OUTPUT_TOKENS},
    )
    blocks = resp["output"]["message"]["content"]
    out = "".join(b["text"] for b in blocks if "text" in b)
    if resp.get("stopReason") == "max_tokens":
        out = ""  # a cut-off reply may have lost its last finding or its closing marker; treat it as no verdict
    return out, {k: resp["usage"].get(k, 0) for k in USAGE_KEYS}


# ---------- verdict parsing ----------


VERDICT_LINE = re.compile(r"^[ \t]*(?:\*\*)?Verdict:(?:\*\*)?[ \t]*(?:\*\*)?(PASS|BLOCK)\b", re.MULTILINE)


def has_marker(text: str, marker: str, head_sha: str) -> bool:
    return re.search(rf"^\s*\[{re.escape(marker)}\]\s+{head_sha}\s*$", text, re.MULTILINE) is not None


def blocking_items(text: str) -> list[dict]:
    """Split the review into `### BLOCKING` sections and read their labelled lines."""
    items = []
    for section in re.split(r"^[ \t]*###[ \t]+", text, flags=re.MULTILINE)[1:]:
        title, _, rest = section.partition("\n")
        if not title.strip("* ").upper().startswith("BLOCKING"):
            continue
        item = {"title": title.split(":", 1)[-1].strip("* ")}
        for key in ("Location", "Trigger", "Outcome", "Anchor"):
            # accepts `Trigger: x`, `**Trigger:** x` and `**Trigger**: x`; the value stays on its own line
            m = re.search(rf"^[ \t]*(?:\*\*)?{key}(?:\*\*)?:(?:\*\*)?[ \t]*(\S.*)$", rest, re.MULTILINE)
            value = m.group(1).strip() if m else ""
            # an empty bold label (`**Trigger:**`) leaves only markup behind; that is no value
            item[key.lower()] = value if value.strip("*_ \t") else ""
        items.append(item)
    return items


def substantiated(item: dict) -> bool:
    m = re.match(r"[`*\s]*([a-z][a-z-]*)", item["anchor"].lower())
    return bool(item["trigger"]) and bool(item["outcome"]) and bool(m) and m.group(1) in ANCHORS


def decide(text: str, head_sha: str) -> dict:
    """Return the lane's verdict: PASS, BLOCK or INCOMPLETE (no reviewed marker for this head)."""
    if not has_marker(text, "AI-REVIEWED", head_sha) or not VERDICT_LINE.search(text):
        return {"verdict": "INCOMPLETE", "items": [], "dropped": 0}
    items = blocking_items(text)
    kept = [i for i in items if substantiated(i)]
    if has_marker(text, "BLOCK-MERGE", head_sha) and kept:
        return {"verdict": "BLOCK", "items": kept, "dropped": len(items) - len(kept)}
    said_block = VERDICT_LINE.search(text).group(1) == "BLOCK"
    if kept and said_block:
        # a substantiated BLOCK that lost its closing marker is no verdict, not a pass
        return {"verdict": "INCOMPLETE", "items": [], "dropped": 0}
    # a BLOCK whose items all miss the bar is published as PASS, without the rejected reply
    rejected = bool(items) or said_block or has_marker(text, "BLOCK-MERGE", head_sha)
    return {"verdict": "PASS", "items": [], "dropped": len(items), "rejected_block": rejected}


# ---------- output hygiene ----------

# pieces of the PEM and Authorization patterns below
_NL = r"(?:\r?\n[ \t>]*|\\n)"  # a line break, also inside quotes (`> `) or as an escaped `\n`
_PEM_LABEL = r"[A-Z0-9 ]*PRIVATE KEY[A-Z ]*-----"
_AUTH = r"\b((?i:(?:proxy-)?authorization)[\"']?\s*[:=]\s*[\"']?"
_PARAM = r"[A-Za-z-]+\s*=\s*(?:\"[^\"\r\n]*\"|[^\s,\"'`<>]+)"  # name=value or name="value"

REDACTIONS = [
    # PEM private key: the BEGIN line, any Proc-Type/DEK-Info style headers and the blank line after
    # them, the base64 body and the END line if present. A blank or non-base64 line ends the match.
    (re.compile(rf"-----BEGIN {_PEM_LABEL}(?:(?:{_NL}[A-Za-z-]+:[^\r\n\\]*)+(?:{_NL}(?={_NL}))?)?"
                rf"(?:{_NL}[A-Za-z0-9+/=]+)*(?:{_NL}-----END {_PEM_LABEL})?"), "<redacted-private-key>"),
    # Authorization values. Digest and SigV4 carry a list of parameters, spaces allowed around = and ,
    (re.compile(_AUTH + rf"(?i:digest|aws4-hmac-sha256)\s+){_PARAM}(?:\s*,\s*{_PARAM})*"), r"\1<redacted>"),
    (re.compile(_AUTH + r"(?i:bearer|basic|token|negotiate)\s+)(?![{$<])[^\s\"'`<>,]+"), r"\1<redacted>"),
    # no scheme: a long opaque value
    (re.compile(_AUTH + r")(?![{$<])[\w.~+/=-]{16,}"), r"\1<redacted>"),
    # a bearer token anywhere else
    (re.compile(r"\b((?i:bearer)\s+)(?![{$<])[\w.~+/=-]{16,}"), r"\1<redacted>"),
    # JWT (header.payload[.signature]); the header is base64url JSON, so it starts with eyJ
    (re.compile(r"(?<![\w-])eyJ[\w-]{7,}\.[\w-]{2,}(?:\.[\w-]+){0,3}"), "<redacted-jwt>"),
    (re.compile(r"(?<![A-Za-z0-9_])(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
     "<redacted-github-token>"),
    (re.compile(r"arn:aws[a-z-]*:[^\s`'\"<>)]+"), "arn:<redacted>"),
    (re.compile(r"\b(?:AKIA|ASIA|ABIA|ACCA)[A-Z0-9]{16}\b"), "<redacted-key-id>"),
    (re.compile(r"(?i)(secret[_ -]?access[_ -]?key|session[_ -]?token|aws_secret\w*)(\s*[:=]\s*)\S+"),
     r"\1\2<redacted>"),
    # secret-key shape; an all-lowercase-hex 40 (a git SHA) is left readable
    (re.compile(r"(?<![A-Za-z0-9/+=])(?=[A-Za-z0-9/+]{0,39}[A-Z/+])[A-Za-z0-9/+]{40}(?![A-Za-z0-9/+=])"),
     "<redacted-40>"),
    (re.compile(r"(?<![\w/+=-])[A-Za-z0-9/+=]{200,}"), "<redacted-token>"),
    (re.compile(r"(?<!\d)\d{12}(?!\d)"), "<account-id>"),
]


def redact(text: str, keep: tuple[str, ...] = ()) -> str:
    """Remove account IDs, ARNs and credential shapes. Strings in `keep` (such as the head SHA) survive."""
    saved = {f"\0{i}\0": k for i, k in enumerate(keep)}
    for placeholder, k in saved.items():
        text = text.replace(k, placeholder)
    for pattern, repl in REDACTIONS:
        text = pattern.sub(repl, text)
    for placeholder, k in saved.items():
        text = text.replace(placeholder, k)
    return re.sub("@(?!\u200b)", "@\u200b", text)  # no mentions or team pings from model text


PLACEHOLDER = re.compile(r"<(?:redacted|account-id)[a-z0-9-]*>")


def truncate(text: str, limit: int) -> str:
    """Cut redacted text to `limit` characters without splitting a redaction placeholder."""
    if len(text) <= limit:
        return text
    for m in PLACEHOLDER.finditer(text, max(0, limit - 40), limit + 40):
        if m.start() < limit < m.end():
            return text[:m.start()]
    return text[:limit]


def comment_marker(lane: str) -> str:
    return f"<!-- ai-review-lane:{lane} -->"


def render_comment(lane: str, head_sha: str, result: dict, review_text: str, usage: dict) -> str:
    name = LANES[lane]["name"]
    verdict = result["verdict"]
    lines = [
        comment_marker(lane),
        f"## AI review ({name}): {verdict}",
        f"Commit `{head_sha}` against base `{result.get('base_sha', 'unknown')}`, model `{LANES[lane]['model']}`. "
        "Advisory only; this check does not block merging.",
        "",
    ]
    keep = (head_sha, result.get("base_sha", head_sha), comment_marker(lane))
    if verdict == "INCOMPLETE":
        lines.append("The review produced no verdict for this commit. Re-run the job to try again.")
    elif result.get("rejected_block"):
        lines.append("The model proposed a block, but no blocking item met the bar (a Trigger, an Outcome and a "
                     "rule Anchor), so the verdict is PASS.")
    else:
        # redact before cutting, so a secret straddling the limit is never left half-matched
        review = truncate(redact(review_text.strip(), keep=keep), COMMENT_LIMIT)
        lines += ["<details><summary>Review</summary>", "", review, "", "</details>"]
    if result.get("dropped") and not result.get("rejected_block"):
        lines.append(f"\n{result['dropped']} blocking item(s) without a Trigger, Outcome and rule Anchor were ignored.")
    tokens_in = usage["inputTokens"] + usage.get("cacheReadInputTokens", 0) + usage.get("cacheWriteInputTokens", 0)
    lines.append(f"\nTokens: {tokens_in} in, {usage['outputTokens']} out (both passes).")
    return redact("\n".join(lines), keep=keep)


# ---------- main ----------


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lane", choices=sorted(LANES), required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    import boto3  # imported here so the unit tests need no AWS SDK
    from botocore.config import Config

    data, out = pathlib.Path(a.data), pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    meta = json.loads((data / "pr.json").read_text())
    head_sha = meta["head_sha"]
    model = LANES[a.lane]["model"]
    client = boto3.client("bedrock-runtime", region_name=REGION,
                          config=Config(read_timeout=900, retries={"max_attempts": 4, "mode": "adaptive"}))
    nonce = secrets.token_hex(8)
    context = code_context(data, nonce)
    memory = memory_context(data, a.lane, nonce)

    discovery, u1 = converse(client, model, prompt("discovery", head_sha, context, memory=memory))
    usage = {k: u1[k] for k in u1}
    if has_marker(discovery, "AI-DISCOVERY", head_sha):
        review, u2 = converse(client, model,
                              prompt("falsification", head_sha, context, discovery, nonce, memory=memory))
        usage = {k: usage[k] + u2[k] for k in usage}
    else:
        review = ""
    result = decide(review, head_sha)
    result.update(lane=a.lane, head_sha=head_sha, base_sha=meta["base_sha"], model=model, usage=usage)
    (out / "result.json").write_text(json.dumps(result, indent=1))
    (out / "comment.md").write_text(render_comment(a.lane, head_sha, result, review, usage))
    print(f"{a.lane}: {result['verdict']} ({len(result['items'])} blocking), tokens {usage}")


if __name__ == "__main__":
    main()
