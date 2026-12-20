#!/usr/bin/env python3
"""Compare a repository's settings and rulesets on GitHub with the file
that says what they should be, .github/settings-expected.json.

The actions settings/compare and settings/report run it on a schedule, in
each project's settings workflow, and open an issue when they differ: a
changed rule reaches the owner's phone (docs/release-process.md,
section 13).

    watch_settings.py                     # compare; 0 same, 1 differ, 2 error
    watch_settings.py --report out.md     # and write the report there
    watch_settings.py --from-api          # read the file from GitHub, at GITHUB_SHA
    watch_settings.py --snapshot          # print the settings now, in the file's form

It reads GH_TOKEN, and GITHUB_REPOSITORY (or --repo). A setting the token
can't read is "hidden": it differs, unless the file's may_be_hidden lists
it. Only the standard library, so it runs on a bare runner.
"""

import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request

EXPECTED = ".github/settings-expected.json"
API = os.environ.get("GITHUB_API_URL", "https://api.github.com")
HIDDEN = "(hidden from this token)"

# The repository's settings that decide how a change reaches main.
REPOSITORY_KEYS = [
    "visibility",
    "default_branch",
    "archived",
    "allow_auto_merge",
    "allow_squash_merge",
    "allow_merge_commit",
    "allow_rebase_merge",
    "squash_merge_commit_title",
    "squash_merge_commit_message",
    "delete_branch_on_merge",
]


class Hidden(Exception):
    """The token may not read this."""

# GitHub's API answers a server error now and then (a 503 cost
# tiny-test-harness #33 its pack): a read is tried again after a wait.
RETRY_WAITS = (2, 5, 10)  # seconds before the second, third and fourth try
TRANSIENT = {500, 502, 503, 504}


def fetch(req, retry=True):
    """The JSON answer to req, a read tried again on a server error or a
    lost connection; a write (retry=False) is tried once."""
    for wait in (*RETRY_WAITS, None):
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as e:
            if not retry or wait is None or e.code not in TRANSIENT:
                raise
            why = f"{e.code} {e.reason}"
        except (urllib.error.URLError, TimeoutError) as e:
            if not retry or wait is None:
                raise
            why = str(e)
        print(f"{req.get_method()} {req.full_url}: {why}; trying again in {wait} s", file=sys.stderr)
        time.sleep(wait)


def get(path, token):
    request = urllib.request.Request(
        API + path,
        headers={
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Authorization": f"Bearer {token}",
            "User-Agent": "watch-settings",
        },
    )
    try:
        return fetch(request)
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):
            raise Hidden(path) from e
        raise


def rule_map(rules):
    """Rules keyed by type; a list of status checks sorted, so order
    doesn't count."""
    out = {}
    for rule in rules:
        params = dict(rule.get("parameters") or {})
        checks = params.get("required_status_checks")
        if checks is not None:
            params["required_status_checks"] = sorted(
                f"{c['context']} (app {c.get('integration_id', 'any')})" for c in checks
            )
        out[rule["type"]] = params
    return out


def snapshot(repo, token):
    state = {}
    r = get(f"/repos/{repo}", token)
    state["repository"] = {k: r.get(k, HIDDEN) for k in REPOSITORY_KEYS}

    try:
        reporting = get(f"/repos/{repo}/private-vulnerability-reporting", token)
        state["private_vulnerability_reporting"] = reporting["enabled"]
    except Hidden:
        state["private_vulnerability_reporting"] = HIDDEN

    try:
        people = get(f"/repos/{repo}/collaborators?affiliation=all&per_page=100", token)
        state["collaborators"] = {p["login"]: p["role_name"] for p in people}
    except Hidden:
        state["collaborators"] = HIDDEN

    rulesets = {}
    for summary in get(f"/repos/{repo}/rulesets?includes_parents=true", token):
        rs = get(f"/repos/{repo}/rulesets/{summary['id']}", token)
        rulesets[rs["name"]] = {
            "source": rs.get("source"),
            "target": rs.get("target"),
            "enforcement": rs.get("enforcement"),
            "conditions": rs.get("conditions"),
            "bypass_actors": rs.get("bypass_actors", HIDDEN),
            "rules": rule_map(rs.get("rules", [])),
        }
    state["rulesets"] = rulesets
    return state


def flatten(value, prefix=""):
    """Dicts into path: value; lists and scalars are values."""
    if isinstance(value, dict) and value:
        out = {}
        for k, v in value.items():
            out.update(flatten(v, f"{prefix}/{k}" if prefix else k))
        return out
    return {prefix: value}


_ABSENT = object()


def show(value):
    return "(absent)" if value is _ABSENT else json.dumps(value)


def compare(expected, now):
    may_be_hidden = set(expected.get("may_be_hidden", []))
    want = flatten({k: v for k, v in expected.items() if k != "may_be_hidden"})
    have = flatten(now)
    differ, hidden = [], []
    for path in sorted(set(want) | set(have)):
        w, h = want.get(path, _ABSENT), have.get(path, _ABSENT)
        if h == HIDDEN and path in may_be_hidden:
            hidden.append(path)
        elif w != h:
            differ.append((path, w, h))
    return differ, hidden, len(want)


def report(repo, expected, differ, hidden, checked):
    lines = [f"Settings of {repo} against `{expected}`: {checked} checked.", ""]
    if differ:
        lines += [
            f"**{len(differ)} differ.** If you changed them on purpose, change "
            f"`{expected}` to match, in a pull request; if not, find out who did.",
            "",
            "| Setting | Expected | Now |",
            "|---|---|---|",
        ]
        lines += [f"| `{p}` | `{show(w)}` | `{show(h)}` |" for p, w, h in differ]
    else:
        lines.append("**All match.**")
    if hidden:
        lines += ["", "Not visible to this token, so not checked:", ""]
        lines += [f"- `{p}`" for p in hidden]
    return "\n".join(lines) + "\n"


def read_expected(args, token):
    if not args.from_api:
        with open(args.expected) as f:
            return json.load(f)
    ref = os.environ["GITHUB_SHA"]
    item = get(f"/repos/{args.repo}/contents/{args.expected}?ref={ref}", token)
    return json.loads(base64.b64decode(item["content"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY"))
    parser.add_argument("--expected", default=EXPECTED)
    parser.add_argument("--from-api", action="store_true", help="read the file from GitHub, at GITHUB_SHA")
    parser.add_argument("--report", help="write the report to this file too")
    parser.add_argument("--snapshot", action="store_true", help="print the settings now")
    args = parser.parse_args()
    token = os.environ.get("GH_TOKEN")
    if not args.repo or not token:
        sys.exit("needs GH_TOKEN, and GITHUB_REPOSITORY or --repo")

    def emit(text):
        print(text, end="")
        if args.report:
            with open(args.report, "w") as f:
                f.write(text)

    # Any failure to read is reported, as an error, never as a match.
    try:
        now = snapshot(args.repo, token)
    except Exception as e:
        emit(f"The watcher couldn't read the settings of {args.repo}: {e}\n")
        return 2
    if args.snapshot:
        print(json.dumps(now, indent=2))
        return 0
    try:
        expected = read_expected(args, token)
    except Exception as e:
        emit(f"The watcher couldn't read `{args.expected}` of {args.repo}: {e}\n")
        return 2

    differ, hidden, checked = compare(expected, now)
    emit(report(args.repo, args.expected, differ, hidden, checked))
    return 1 if differ else 0


if __name__ == "__main__":
    sys.exit(main())
