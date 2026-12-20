#!/usr/bin/env python3
"""Compute the evidence pack of a pull request (docs/release-process.md,
sections 6 and 14): the card, the change map, the intent, the
verification and the flags, and whether the agent's explanation names
every flag.

    pack.py --pr N                          # compute; print the pack
    pack.py --pr N --json out.json          # and write it as JSON
    pack.py --pr N --post --run-url URL     # and keep it as the pull request's comment and status
    pack.py --pr N --config-file FILE       # an adapter on disk, not main's

Everything is read through GitHub's API: the pull request's commits are
data, and nothing from them runs. The adapter, .github/evidence.toml, is
read at GITHUB_SHA, which on workflow_run is main's. Exit status: 0 the evidence passes, 1 it fails, 2 it couldn't
be computed. Only Python's standard library.
"""

import argparse
import base64
import json
import os
import re
import sys
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request

API = os.environ.get("GITHUB_API_URL", "https://api.github.com")
CONFIG = ".github/evidence.toml"
CONTEXT = "evidence"
MARK = "<!-- evidence-pack -->"
DEPENDABOT = "dependabot[bot]"
MAX_FILES = 3000  # GitHub lists no more of a pull request's files

RED, AMBER = "red", "amber"
LIGHT = {"green": "🟢", AMBER: "🟡", RED: "🔴", "none": "⚪"}

# Flags that need no explanation: E1 is the rule itself; V2 goes away
# when CI finishes, and the pack is computed again then.
SELF_EXPLAINED = {"E1", "V2"}


class ApiError(Exception):
    pass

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


def request(method, path, token, body=None):
    url = path if path.startswith("http") else API + path
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Authorization": f"Bearer {token}",
            "User-Agent": "evidence-pack",
        },
    )
    try:
        return fetch(req, retry=method == "GET" or path == "/graphql")
    except urllib.error.HTTPError as e:
        raise ApiError(f"{method} {path}: {e.code} {e.reason}") from e


def get(path, token):
    return request("GET", path, token)


def get_all(path, token, limit=MAX_FILES):
    """Every page of a list, up to limit items."""
    items, page = [], 1
    sep = "&" if "?" in path else "?"
    while len(items) < limit:
        batch = get(f"{path}{sep}per_page=100&page={page}", token)
        items += batch
        if len(batch) < 100:
            break
        page += 1
    return items[:limit]


# The adapter


def glob_regex(pattern):
    """A path pattern: * within a directory, ** across them."""
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pattern[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif pattern[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    return re.compile(out + r"\Z")


class Config:
    """The project's adapter: its areas, in order, each with its paths and
    markers (docs, process, sensitive, api), and what CI can't test."""

    MARKERS = {"docs", "process", "sensitive", "api"}

    def __init__(self, data):
        self.areas = []
        for name, area in data.get("areas", {}).items():
            markers = set(area.get("markers", []))
            unknown = markers - self.MARKERS
            if unknown:
                raise ValueError(f"area {name}: unknown markers {sorted(unknown)}")
            self.areas.append((name, [glob_regex(p) for p in area["paths"]], markers))
        self.cant_test = {
            what: [glob_regex(p) for p in paths] for what, paths in data.get("cant_test", {}).items()
        }

    def area_of(self, path):
        for name, patterns, _ in self.areas:
            if any(p.match(path) for p in patterns):
                return name
        return None

    def markers(self, name):
        return next(m for n, _, m in self.areas if n == name)

    def cant_test_for(self, path):
        return [what for what, patterns in self.cant_test.items() if any(p.match(path) for p in patterns)]


# Reading the description


def parse_body(body):
    lines = (body or "").replace("\r\n", "\n").split("\n")
    first = next((line.strip() for line in lines if line.strip()), "")
    intent = first[len("Intent:") :].strip() if first.startswith("Intent:") else None

    areas = None
    for line in lines:
        if line.startswith("Areas:"):
            areas = [a.strip() for a in line[len("Areas:") :].split(",") if a.strip()]
            break

    explanation, inside = [], False
    for line in lines:
        if re.match(r"##\s+Explanation\s*$", line.strip()):
            inside = True
        elif inside and line.startswith("## "):
            break
        elif inside:
            explanation.append(line)
    explained = set(re.findall(r"\b([A-Z]\d)\b", "\n".join(explanation)))

    blind = next((line.split(":", 1)[1].strip() for line in lines if line.startswith("Blind spots:")), None)
    return {
        "intent": intent,
        "areas": areas,
        "explained": explained,
        "has_explanation": inside,
        "blind_spots": blind,
    }


# The pack


def compute(pr, files, commits, checks, config, edited_after_approval=False):
    """pr: number, head_sha, author, body. files: filename, additions,
    deletions. commits: sha, message. checks: name, state (success,
    failure, pending or missing)."""
    dependabot = pr["author"] == DEPENDABOT
    body = parse_body(pr.get("body"))
    if dependabot:
        body["intent"] = "a dependency update (Dependabot)"
    flags = []

    def flag(fid, light, text):
        flags.append({"id": fid, "light": light, "text": text})

    touched, unmapped, cant_test = {}, [], {}
    for f in files:
        path = f["filename"]
        name = config.area_of(path)
        if name is None:
            unmapped.append(path)
            name = "(no area)"
        area = touched.setdefault(name, {"files": 0, "added": 0, "removed": 0, "paths": []})
        area["files"] += 1
        area["added"] += f.get("additions", 0)
        area["removed"] += f.get("deletions", 0)
        area["paths"].append(path)
        for what in config.cant_test_for(path):
            cant_test.setdefault(what, []).append(path)
    mapped = [a for a in touched if a != "(no area)"]
    markers = {a: sorted(config.markers(a)) for a in mapped}

    if body["intent"] is None:
        flag("I1", RED, "The description doesn't begin with `Intent:`.")
    named = body["areas"]
    if dependabot:
        named = None
    elif not named:
        flag("I2", AMBER, "The intent names no areas (`Areas:`), so nothing can be outside the plan.")
    outside = [a for a in mapped if named and a not in named]
    if outside:
        flag("I3", AMBER, "Areas touched that the intent doesn't name: " + ", ".join(outside) + ".")
    if unmapped:
        flag("A1", AMBER, f"{len(unmapped)} changed path(s) in no area of the area map.")
    process = [a for a in mapped if "process" in markers[a]]
    sensitive = [a for a in mapped if "sensitive" in markers[a]]
    if process:
        flag("P1", AMBER, "A process area touched: " + ", ".join(process) + ".")
    if sensitive:
        flag("S1", AMBER, "A sensitive area touched: " + ", ".join(sensitive) + ".")
    failed = [c["name"] for c in checks if c["state"] == "failure"]
    waiting = [c["name"] for c in checks if c["state"] in ("pending", "missing")]
    if failed:
        flag("V1", RED, "Required checks failed: " + ", ".join(failed) + ".")
    if waiting:
        flag("V2", AMBER, "Required checks not finished: " + ", ".join(waiting) + ".")
    if cant_test:
        flag("V3", AMBER, "Touches what CI can't test: " + ", ".join(cant_test) + ".")

    needing = [f["id"] for f in flags if f["id"] not in SELF_EXPLAINED]
    unexplained = [] if dependabot else [i for i in needing if i not in body["explained"]]
    if unexplained:
        flag("E1", RED, "The explanation doesn't name: " + ", ".join(unexplained) + ".")

    if process or dependabot:
        tier = "process"
    elif sensitive:
        tier = "high"
    elif mapped and not unmapped and all("docs" in markers[a] for a in mapped):
        tier = "low"
    else:
        tier = "normal"

    if not checks:
        gates = "none"
    elif failed:
        gates = RED
    elif waiting:
        gates = AMBER
    else:
        gates = "green"

    fails = [f["id"] for f in flags if f["id"] in ("I1", "E1")]
    return {
        "pr": pr["number"],
        "head_sha": pr["head_sha"],
        "author": pr["author"],
        "dependabot": dependabot,
        "intent": body["intent"],
        "areas_named": named,
        "touched": touched,
        "markers": markers,
        "outside_plan": outside,
        "unmapped": unmapped,
        "cant_test": cant_test,
        "tier": tier,
        "checks": checks,
        "gates": gates,
        "commits": [{"sha": c["sha"], "message": c["message"].split("\n", 1)[0]} for c in commits],
        "flags": flags,
        "explained": sorted(i for i in needing if i in body["explained"]),
        "needing_explanation": needing,
        "blind_spots": body["blind_spots"],
        "files_incomplete": len(files) >= MAX_FILES,
        "edited_after_approval": edited_after_approval,
        "passes": not fails,
        "fails_on": fails,
    }


# Showing it


def cell(text):
    """Text from the pull request, safe in a table cell or a line."""
    text = str(text).replace("\\", "\\\\").replace("|", "\\|").replace("<", "&lt;").replace("\n", " ")
    return text


def card(r):
    reds = sum(f["light"] == RED for f in r["flags"])
    ambers = sum(f["light"] == AMBER for f in r["flags"])
    passed = sum(c["state"] == "success" for c in r["checks"])
    areas = " · ".join(r["touched"]) or "none"
    if not r["areas_named"] and not r["dependabot"]:
        outside = "unknown, no areas named"
    else:
        outside = ", ".join(r["outside_plan"]) or "none"
    verdict = "✅ passes" if r["passes"] else "❌ fails on " + ", ".join(r["fails_on"])
    lines = [
        MARK,
        f"### Evidence for {r['head_sha'][:7]} · risk: **{r['tier']}**",
        "",
        f"**Intent:** {cell(r['intent'] or '(none)')}  ",
        f"**Areas:** {cell(areas)} · outside the plan: {cell(outside)}  ",
        f"{LIGHT[r['gates']]} gates {passed}/{len(r['checks'])} · ⚪ contract · ⚪ boundaries · ⚪ security  ",
        f"**Flags:** {reds} red, {ambers} amber · explained {len(r['explained'])}/{len(r['needing_explanation'])}"
        f" · {verdict}",
    ]
    if r["edited_after_approval"]:
        lines += ["", "⚠️ **The description was edited after the approval of this commit.**"]
    if r["files_incomplete"]:
        lines += ["", f"⚠️ **Over {MAX_FILES} files: the change map is incomplete.**"]
    return lines


def render(r):
    lines = card(r)
    if r["flags"]:
        lines += ["", "<details><summary>Flags</summary>", "", "| | ID | Why |", "|---|---|---|"]
        lines += [f"| {LIGHT[f['light']]} | {f['id']} | {cell(f['text'])} |" for f in r["flags"]]
        lines += ["", "</details>"]

    lines += ["", "<details><summary>Change map</summary>", "", "| Area | Files | + | − | Markers |"]
    lines += ["|---|---:|---:|---:|---|"]
    for name, a in r["touched"].items():
        marks = ", ".join(r["markers"].get(name, [])) or ""
        lines.append(f"| {cell(name)} | {a['files']} | {a['added']} | {a['removed']} | {marks} |")
    if r["unmapped"]:
        lines += ["", "In no area: " + ", ".join(f"`{cell(p)}`" for p in r["unmapped"][:20])]
        if len(r["unmapped"]) > 20:
            lines[-1] += f", and {len(r['unmapped']) - 20} more"
    lines += ["", "</details>"]

    named = ", ".join(r["areas_named"]) if r["areas_named"] else "(none)"
    lines += ["", "<details><summary>Intent</summary>", "", f"Areas named: {cell(named)}", ""]
    lines += [f"- `{c['sha'][:7]}` {cell(c['message'])}" for c in r["commits"]]
    lines += ["", "</details>"]

    lines += ["", "<details><summary>Verification</summary>", ""]
    if r["checks"]:
        icon = {"success": "🟢", "failure": "🔴", "pending": "🟡", "missing": "🟡"}
        lines += [f"- {icon[c['state']]} {cell(c['name'])}: {c['state']}" for c in r["checks"]]
    else:
        lines.append("- No required checks.")
    for what, paths in r["cant_test"].items():
        lines.append(f"- CI can't test **{cell(what)}**: {', '.join(f'`{cell(p)}`' for p in paths[:5])}")
    lines.append(f"- Blind spots, by the agent: {cell(r['blind_spots'] or '(not given)')}")
    lines += ["", "</details>"]
    return "\n".join(lines) + "\n"


def status_description(r):
    n = len(r["flags"])
    if r["passes"]:
        return f"{r['tier']} risk; {n} flag(s), each explained or not needing it"
    return f"{r['tier']} risk; fails on {', '.join(r['fails_on'])}"


# Collecting from GitHub


def required_checks(repo, branch, token):
    rules = get(f"/repos/{repo}/rules/branches/{urllib.parse.quote(branch, safe='')}", token)
    names = []
    for rule in rules:
        if rule["type"] == "required_status_checks":
            names += [c["context"] for c in rule["parameters"]["required_status_checks"]]
    return [n for n in dict.fromkeys(names) if n != CONTEXT]


def check_states(repo, sha, names, token):
    runs = get(f"/repos/{repo}/commits/{sha}/check-runs?per_page=100", token)["check_runs"]
    statuses = get(f"/repos/{repo}/commits/{sha}/status", token)["statuses"]
    states = {}
    for run in sorted(runs, key=lambda r: r.get("started_at") or ""):  # the latest wins
        if run["status"] != "completed":
            states[run["name"]] = "pending"
        elif run["conclusion"] in ("success", "neutral", "skipped"):
            states[run["name"]] = "success"
        else:
            states[run["name"]] = "failure"
    for s in statuses:
        states[s["context"]] = {"success": "success", "pending": "pending"}.get(s["state"], "failure")
    return [{"name": n, "state": states.get(n, "missing")} for n in names]


LAST_EDIT = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) { pullRequest(number: $number) { lastEditedAt } }
}"""


def edited_after_approval(repo, number, sha, token):
    """Whether the description was edited after an approval of the head
    commit: GitHub keeps the approval, and the squash takes the
    description as its message (section 14.6, F)."""
    reviews = get_all(f"/repos/{repo}/pulls/{number}/reviews", token)
    approved = [r["submitted_at"] for r in reviews if r["state"] == "APPROVED" and r["commit_id"] == sha]
    if not approved:
        return False
    owner, name = repo.split("/")
    answer = request("POST", "/graphql", token, {"query": LAST_EDIT, "variables": {"owner": owner, "name": name, "number": number}})
    if answer.get("errors"):
        raise ApiError(f"POST /graphql: {answer['errors']}")
    edited = answer["data"]["repository"]["pullRequest"]["lastEditedAt"]
    # Both are ISO 8601 in UTC, so they compare as text.
    return edited is not None and edited > min(approved)


def read_config(args, token):
    if args.config_file:
        with open(args.config_file, "rb") as f:
            return Config(tomllib.load(f))
    ref = os.environ["GITHUB_SHA"]
    item = get(f"/repos/{args.repo}/contents/{args.config}?ref={ref}", token)
    return Config(tomllib.loads(base64.b64decode(item["content"]).decode()))


def collect(args, token):
    pr = get(f"/repos/{args.repo}/pulls/{args.pr}", token)
    info = {
        "number": pr["number"],
        "head_sha": pr["head"]["sha"],
        "author": pr["user"]["login"],
        "body": pr.get("body") or "",
    }
    files = get_all(f"/repos/{args.repo}/pulls/{args.pr}/files", token)
    commits = [
        {"sha": c["sha"], "message": c["commit"]["message"]}
        for c in get_all(f"/repos/{args.repo}/pulls/{args.pr}/commits", token, limit=250)
    ]
    names = required_checks(args.repo, pr["base"]["ref"], token)
    checks = check_states(args.repo, info["head_sha"], names, token)
    edited = edited_after_approval(args.repo, args.pr, info["head_sha"], token)
    return info, files, commits, checks, edited


def post(args, r, text, token):
    comments = get_all(f"/repos/{args.repo}/issues/{args.pr}/comments", token)
    mine = [c for c in comments if c["body"].startswith(MARK) and c["user"]["type"] == "Bot"]
    if mine:
        request("PATCH", f"/repos/{args.repo}/issues/comments/{mine[0]['id']}", token, {"body": text})
    else:
        request("POST", f"/repos/{args.repo}/issues/{args.pr}/comments", token, {"body": text})
    status = {
        "state": "success" if r["passes"] else "failure",
        "context": CONTEXT,
        "description": status_description(r)[:140],
    }
    if args.run_url:
        status["target_url"] = args.run_url
    request("POST", f"/repos/{args.repo}/statuses/{r['head_sha']}", token, status)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY"))
    parser.add_argument("--pr", type=int, required=True)
    parser.add_argument("--config", default=CONFIG, help="the adapter's path in the repository")
    parser.add_argument("--config-file", help="an adapter on disk instead, for trying one out")
    parser.add_argument("--json", help="write the pack as JSON here")
    parser.add_argument("--markdown", help="write the pack as Markdown here")
    parser.add_argument("--post", action="store_true", help="keep it as the comment and the status")
    parser.add_argument("--run-url", help="the status links here")
    args = parser.parse_args()
    token = os.environ.get("GH_TOKEN")
    if not args.repo or not token:
        sys.exit("needs GH_TOKEN, and GITHUB_REPOSITORY or --repo")

    try:
        config = read_config(args, token)
        info, files, commits, checks, edited = collect(args, token)
    except Exception as e:  # reported as an error, never as a pass
        print(f"The evidence couldn't be computed for #{args.pr}: {e}", file=sys.stderr)
        return 2
    r = compute(info, files, commits, checks, config, edited)
    text = render(r)
    print(text, end="")
    if args.markdown:
        with open(args.markdown, "w") as f:
            f.write(text)
    if args.json:
        with open(args.json, "w") as f:
            json.dump(r, f, indent=2)
    if args.post:
        post(args, r, text, token)
    return 0 if r["passes"] else 1


if __name__ == "__main__":
    sys.exit(main())
