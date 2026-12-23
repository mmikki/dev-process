#!/usr/bin/env python3
"""Compute the evidence pack of a pull request (docs/release-process.md,
sections 6, 14 and 15): the card, the change map, the intent, the
verification, the gate log, the contract delta and the flags, and whether the agent's
explanation names every flag.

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
import collections
import json
import os
import re
import sys
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request

# contract.py, beside this file: -I leaves this directory off the path.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import contract as contract_delta  # noqa: E402
import contract_c  # noqa: E402

API = os.environ.get("GITHUB_API_URL", "https://api.github.com")
CONFIG = ".github/evidence.toml"
CONTEXT = "evidence"
MARK = "<!-- evidence-pack -->"
DEPENDABOT = "dependabot[bot]"
MAX_FILES = 3000  # GitHub lists no more of a pull request's files

RED, AMBER = "red", "amber"
LIGHT = {"green": "🟢", AMBER: "🟡", RED: "🔴", "none": "⚪"}

# Flags that need no explanation: E1 is the rule itself; V2 goes away
# when CI finishes, and the pack is computed again then; C3 fails
# whatever the explanation says (section 6.2); D1 is the owner's.
SELF_EXPLAINED = {"E1", "V2", "C3", "D1"}

# Decision D (section 15.4): in the process tier, these red flags need
# the approval of the head commit to name them: `ack G1, C2`.
NEEDS_ACK = {"G1", "G2", "G3", "G4", "G5", "G6", "C2"}
ACK = re.compile(r"\back\b[:\s]*((?:[A-Z]\d+\b[\s,]*)+)", re.I)


class ApiError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status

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
        raise ApiError(f"{method} {path}: {e.code} {e.reason}", e.code) from e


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


# The gate log (section 15.1): what makes a gate weaker, and, read the
# other way, stronger.
GATES = {
    "G1": ("A test removed", "a test added"),
    "G2": ("A test skipped, or marked to fail", "a skip or mark removed"),
    "G3": ("A coverage floor lowered", "a floor raised"),
    "G4": ("A suppression added", "a suppression removed"),
    "G5": ("A warning or sanitizer flag removed", "a flag added"),
    "G6": ("A check removed", "a check added"),
}
UNREAD = "G7"  # a watched file whose diff GitHub doesn't give
KINDS = ("removed", "added", "lowered")


class Gate:
    """One rule of the gate log, from the adapter's [[gates]]: the gate's
    ID, the files it watches, and a pattern whose matches make the gate
    weaker when they are removed (removed), when they are added (added),
    or when their number goes down (lowered: groups name and number).
    A match is named by the pattern's first group that took part in it, or
    by the whole match if none did. With words, that name is split into
    words, each a match: a step taken out of a list is one removed. With
    renames, a match removed and another added in the same block of changed
    lines is a rename, not a removal, paired in order: tests whose names
    changed."""

    def __init__(self, data):
        self.id = data["id"]
        if self.id not in GATES:
            raise ValueError(f"gates: unknown ID {self.id} (one of {', '.join(GATES)})")
        kinds = [k for k in KINDS if k in data]
        if len(kinds) != 1:
            raise ValueError(f"gates {self.id}: give exactly one of {', '.join(KINDS)}")
        self.kind = kinds[0]
        self.pattern = re.compile(data[self.kind])
        if self.kind == "lowered" and self.pattern.groups < 2:
            raise ValueError(f"gates {self.id}: lowered needs two groups, the name and the number")
        self.paths = [glob_regex(p) for p in data["paths"]]
        self.words = data.get("words", False)
        self.renames = data.get("renames", False)
        if self.renames and (self.kind != "removed" or self.words):
            raise ValueError(f"gates {self.id}: renames only with removed, and not with words")

    def watches(self, path):
        return any(p.match(path) for p in self.paths)

    @staticmethod
    def name(m):
        """What a match is called: its first group that took part, so that a
        pattern can have a group in each alternative, or the whole match."""
        return next((g for g in m.groups() if g is not None), m.group(0))

    def matches(self, line):
        """The names this line holds: (name, number or None)."""
        out = []
        for m in self.pattern.finditer(line):
            if self.kind == "lowered":
                out.append((m.group(1), float(m.group(2))))
            elif self.words:
                out += [(w, None) for w in re.findall(r"[\w.+=-]+", self.name(m))]
            else:
                out.append((self.name(m).strip(), None))
        return out


def diff_lines(patch):
    """The removed and added lines of a file's patch, as GitHub gives it:
    (sign, line number in the old or the new file, text, block), where a
    block is a run of changed lines with no unchanged line between."""
    old = new = block = 0
    for line in (patch or "").split("\n"):
        hunk = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)", line)
        if hunk:
            old, new = int(hunk.group(1)), int(hunk.group(2))
            block += 1
        elif line.startswith("-"):
            yield "-", old, line[1:], block
            old += 1
        elif line.startswith("+"):
            yield "+", new, line[1:], block
            new += 1
        elif not line.startswith("\\"):  # "\ No newline at end of file"
            old += 1
            new += 1
            block += 1


def gate_log(files, gates):
    """The gates a change makes weaker and stronger, and the matches it
    renames, each item with its gate, name, file and line; and the
    watched files it couldn't read."""
    weaker, stronger, renamed, unread = [], [], [], []
    for gate in gates:
        seen = {"-": collections.Counter(), "+": collections.Counter()}
        where = {}
        numbers = {"-": {}, "+": {}}
        for f in files:
            path = f["filename"]
            if not gate.watches(path):
                continue
            if "patch" not in f:
                if f.get("additions", 0) + f.get("deletions", 0) and path not in unread:
                    unread.append(path)
                continue
            blocks = {}
            for sign, number, text, block in diff_lines(f["patch"]):
                for name, value in gate.matches(text):
                    blocks.setdefault(block, {"-": [], "+": []})[sign].append((name, f"{path}:{number}"))
                    if value is not None:
                        numbers[sign].setdefault(name, value)
            for block in blocks.values():
                gone, came = block["-"], block["+"]
                if gate.renames:
                    # In one block of changed lines, the names removed and
                    # added pair up in order: a list of tests renamed. A
                    # name on both sides only moved.
                    both = {n for n, _ in gone} & {n for n, _ in came}
                    gone = [g for g in gone if g[0] not in both]
                    came = [c for c in came if c[0] not in both]
                    pairs = min(len(gone), len(came))
                    for (before, _), (after, at) in zip(gone[:pairs], came[:pairs], strict=True):
                        renamed.append({"id": gate.id, "name": after, "where": at, "detail": f"was `{before}`"})
                    gone, came = gone[pairs:], came[pairs:]
                for sign, entries in (("-", gone), ("+", came)):
                    for name, at in entries:
                        seen[sign][name] += 1
                        where.setdefault((sign, name), at)

        def item(name, sign, detail=None):
            return {"id": gate.id, "name": name, "where": where[(sign, name)], "detail": detail}

        if gate.kind == "lowered":
            for name, before in numbers["-"].items():
                after = numbers["+"].get(name)
                if after is None or after == before:
                    continue
                text = f"{before:g} → {after:g}"
                (weaker if after < before else stronger).append(item(name, "+", text))
            continue
        gone, came = seen["-"] - seen["+"], seen["+"] - seen["-"]
        worse, better = (gone, came) if gate.kind == "removed" else (came, gone)
        worse_sign = "-" if gate.kind == "removed" else "+"
        better_sign = "+" if worse_sign == "-" else "-"
        weaker += [item(n, worse_sign) for n in worse]
        stronger += [item(n, better_sign) for n in better]
    return weaker, stronger, renamed, unread


class Config:
    """The project's adapter: its areas, in order, each with its paths and
    markers (docs, process, sensitive, api); what CI can't test; and the
    gate log's rules."""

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
        self.gates = [Gate(g) for g in data.get("gates", [])]
        # Whose approval can acknowledge: the review's author_association.
        self.ack_by = set(data.get("ack", {}).get("by", ["OWNER"]))
        contract = data.get("contract", {})
        self.changelog = contract.get("changelog", "CHANGELOG.md")
        self.python = contract_delta.PythonContract(contract["python"], glob_regex) if "python" in contract else None
        self.c = contract_c.CContract(contract["c"], glob_regex) if "c" in contract else None
        self.contract_parts = [p for p in (self.python, self.c) if p is not None]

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


def acknowledged(approval, config):
    """The flag IDs an approval names in `ack ...`, if its author may
    acknowledge; None if there is no such approval."""
    if not approval or approval.get("association") not in config.ack_by:
        return None
    named = set()
    for m in ACK.finditer(approval.get("body") or ""):
        named |= {i.upper() for i in re.findall(r"[A-Za-z]\d+", m.group(1))}
    return named


def compute(pr, files, commits, checks, config, edited_after_approval=False, contract=None, approval=None):
    """pr: number, head_sha, author, body. files: filename, additions,
    deletions. commits: sha, message. checks: name, state (success,
    failure, pending or missing). contract: items, unread and
    breaking_entry, from contract.py; None when no contract file changed.
    approval: the latest approval of the head commit: login,
    association, body; None if there is none."""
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

    weaker, stronger, renamed, unread = gate_log(files, config.gates)
    for gid, (what, _) in GATES.items():
        items = [i for i in weaker if i["id"] == gid]
        if items:
            listed = "; ".join(
                f"`{i['name']}`" + (f" {i['detail']}" if i["detail"] else "") + f" at {i['where']}" for i in items
            )
            flag(gid, RED, f"{what}: {listed}.")
    if unread:
        flag(UNREAD, AMBER, "The gate log couldn't read the diff of: " + ", ".join(unread) + ".")

    items = (contract or {}).get("items", [])
    breaking = [i for i in items if i["breaks"]]
    if [i for i in items if not i["breaks"]]:
        n = collections.Counter(i["change"] for i in items if not i["breaks"])
        counts = ", ".join(f"{v} {k}" for k, v in sorted(n.items()))
        flag("C1", AMBER, f"The public API changed without breaking: {counts}.")
    if breaking:
        listed = "; ".join(f"`{i['key']}` {i['change']}" + (f" ({i['why']})" if i["why"] else "") for i in breaking)
        if contract["breaking_entry"]:
            flag("C2", RED, f"Breaking, with a Breaking entry in the CHANGELOG: {listed}.")
        else:
            flag("C3", RED, f"Breaking, with no Breaking entry in the CHANGELOG's Unreleased section: {listed}.")
    if contract and contract["unread"]:
        flag("C4", AMBER, "The contract couldn't be read from: " + ", ".join(contract["unread"]) + ".")

    process_tier = bool(process) or dependabot
    to_ack = [f["id"] for f in flags if process_tier and f["light"] == RED and f["id"] in NEEDS_ACK]
    acked = acknowledged(approval, config)
    missing_ack = [i for i in to_ack if acked is None or i not in acked]
    if missing_ack:
        if acked is None:
            why = "Not yet approved, by an approval that can acknowledge"
        else:
            why = f"The approval by {approval['login']} doesn't name"
        flag("D1", RED, f"{why}: {', '.join(missing_ack)}. Approve with `ack {', '.join(missing_ack)}`.")

    needing = [f["id"] for f in flags if f["id"] not in SELF_EXPLAINED]
    unexplained = [] if dependabot else [i for i in needing if i not in body["explained"]]
    if unexplained:
        flag("E1", RED, "The explanation doesn't name: " + ", ".join(unexplained) + ".")

    if process_tier:
        tier = "process"
    elif sensitive:
        tier = "high"
    elif mapped and not unmapped and all("docs" in markers[a] for a in mapped):
        tier = "low"
    else:
        tier = "normal"

    if not checks and not config.gates:
        gates = "none"
    elif failed or weaker:
        gates = RED
    elif waiting or unread:
        gates = AMBER
    else:
        gates = "green"

    if not config.contract_parts:
        contract_light = "none"
    elif breaking:
        contract_light = RED
    elif items or (contract and contract["unread"]):
        contract_light = AMBER
    else:
        contract_light = "green"

    fails = [f["id"] for f in flags if f["id"] in ("I1", "C3", "D1", "E1")]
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
        "gate_log": {
            "watched": bool(config.gates),
            "weaker": weaker,
            "stronger": stronger,
            "renamed": renamed,
            "unread": unread,
        },
        "commits": [{"sha": c["sha"], "message": c["message"].split("\n", 1)[0]} for c in commits],
        "flags": flags,
        "contract": {
            "light": contract_light,
            "items": items,
            "unread": (contract or {}).get("unread", []),
            "breaking_entry": (contract or {}).get("breaking_entry", False),
        },
        "ack": {
            "needed": to_ack,
            "missing": missing_ack,
            "by": approval["login"] if approval and acked is not None else None,
        },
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
        f"{LIGHT[r['gates']]} gates {passed}/{len(r['checks'])}{gate_summary(r)}"
        f" · {LIGHT[r['contract']['light']]} contract{contract_summary(r)} · ⚪ boundaries · ⚪ security  ",
        f"**Flags:** {reds} red, {ambers} amber · explained {len(r['explained'])}/{len(r['needing_explanation'])}"
        f" · {verdict}",
    ]
    ack = r["ack"]
    if ack["missing"]:
        lines += ["", f"🔏 **Needs your acknowledgement:** approve with `ack {', '.join(ack['missing'])}`."]
    elif ack["needed"]:
        lines += ["", f"🔏 Acknowledged by {cell(ack['by'])}: {', '.join(ack['needed'])}."]
    if r["edited_after_approval"]:
        lines += ["", "⚠️ **The description was edited after the approval of this commit.**"]
    if r["files_incomplete"]:
        lines += ["", f"⚠️ **Over {MAX_FILES} files: the change map is incomplete.**"]
    return lines


def gate_summary(r):
    log = r["gate_log"]
    if not log["watched"]:
        return ""
    return f", {len(log['weaker'])} weaker, {len(log['stronger'])} stronger"


SHOWN = 20  # items of each list in the gate log's section


def contract_summary(r):
    c = r["contract"]
    if c["light"] == "none":
        return ""
    if not c["items"]:
        return " unchanged"
    n = collections.Counter(i["change"] for i in c["items"])
    breaking = sum(i["breaks"] for i in c["items"])
    parts = [f"{n[k]} {k}" for k in ("added", "changed", "removed") if n[k]]
    return " " + ", ".join(parts) + (f", {breaking} breaking" if breaking else "")


def render_contract(r):
    c = r["contract"]
    if c["light"] == "none":
        return []
    lines = ["", "<details><summary>Contract</summary>", ""]
    if not (c["items"] or c["unread"]):
        lines.append("- The public API didn't change.")
    for i in c["items"][: SHOWN * 3]:
        light = LIGHT[RED] if i["breaks"] else LIGHT[AMBER]
        why = f": {cell(i['why'])}" if i["why"] else ""
        lines.append(f"- {light} `{cell(i['key'])}` {i['change']}{why}")
    if len(c["items"]) > SHOWN * 3:
        lines.append(f"- and {len(c['items']) - SHOWN * 3} more")
    if any(i["breaks"] for i in c["items"]):
        entry = "has" if c["breaking_entry"] else "has **no**"
        lines.append(f"- The CHANGELOG's Unreleased section {entry} Breaking entry.")
    if c["unread"]:
        lines.append(f"- {LIGHT[AMBER]} Not read: " + ", ".join(f"`{cell(p)}`" for p in c["unread"]))
    return lines + ["", "</details>"]


def render_gate_log(r):
    log = r["gate_log"]
    if not log["watched"]:
        return []
    lines = ["", "<details><summary>Gate log</summary>", ""]
    if not (log["weaker"] or log["stronger"] or log["renamed"] or log["unread"]):
        lines.append("- No gate changed.")
    for light, items, side in ((RED, log["weaker"], 0), ("green", log["stronger"], 1)):
        for gid, texts in GATES.items():
            mine = [i for i in items if i["id"] == gid]
            if not mine:
                continue
            what = texts[side][0].upper() + texts[side][1:]
            shown = ", ".join(
                f"`{cell(i['name'])}`" + (f" {i['detail']}" if i["detail"] else "") + f" ({cell(i['where'])})"
                for i in mine[:SHOWN]
            )
            more = f", and {len(mine) - SHOWN} more" if len(mine) > SHOWN else ""
            lines.append(f"- {LIGHT[light]} {gid} {what} ({len(mine)}): {shown}{more}")
    if log["renamed"]:
        shown = ", ".join(
            f"`{cell(i['name'])}` {cell(i['detail'])} ({cell(i['where'])})" for i in log["renamed"][:SHOWN]
        )
        more = f", and {len(log['renamed']) - SHOWN} more" if len(log["renamed"]) > SHOWN else ""
        lines.append(f"- {LIGHT['none']} Renamed ({len(log['renamed'])}): {shown}{more}")
    if log["unread"]:
        unread = ", ".join(f"`{cell(p)}`" for p in log["unread"])
        lines.append(f"- {LIGHT[AMBER]} Not read (no diff from GitHub): {unread}")
    return lines + ["", "</details>"]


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
    lines += render_gate_log(r)
    lines += render_contract(r)
    return "\n".join(lines) + "\n"


def status_description(r):
    n = len(r["flags"])
    if r["passes"]:
        return f"{r['tier']} risk; {n} flag(s), each explained or not needing it"
    if r["fails_on"] == ["D1"]:
        return f"{r['tier']} risk; awaits the approval with `ack {', '.join(r['ack']['missing'])}`"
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


def latest_approval(reviews, sha):
    """The latest approval of the head commit: login, association, body."""
    approvals = [r for r in reviews if r["state"] == "APPROVED" and r["commit_id"] == sha]
    if not approvals:
        return None
    r = max(approvals, key=lambda r: r["submitted_at"])
    return {"login": r["user"]["login"], "association": r.get("author_association"), "body": r.get("body") or ""}


def edited_after_approval(repo, number, sha, token, reviews):
    """Whether the description was edited after an approval of the head
    commit: GitHub keeps the approval, and the squash takes the
    description as its message (section 14.6, F)."""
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


def read_text(repo, path, ref, token):
    """A file's text at ref, or None where it doesn't exist."""
    try:
        item = get(f"/repos/{repo}/contents/{urllib.parse.quote(path)}?ref={ref}", token)
    except ApiError as e:
        if e.status == 404:
            return None
        raise
    if item.get("encoding") != "base64":
        raise ApiError(f"{path}: too large for the contents API")
    return base64.b64decode(item["content"]).decode()


def read_contract(repo, info, files, config, token):
    """The contract delta's input, read at the merge base and the head,
    for each part (Python, C) whose files changed: None when none did."""
    changed = [p for p in config.contract_parts if any(p.watches(f["filename"]) for f in files)]
    if not changed:
        return None
    base = get(f"/repos/{repo}/compare/{info['base_sha']}...{info['head_sha']}", token)["merge_base_commit"]["sha"]
    head = info["head_sha"]
    tree = []
    items, unread = [], []
    for part in changed:
        wanted = [f for f in files if part.watches(f["filename"])]
        for extra in part.extra_paths():
            if extra not in {f["filename"] for f in wanted}:
                wanted.append({"filename": extra, "status": "unchanged"})
        sources = {}
        for f in wanted:
            path = f["filename"]
            old_path = f.get("previous_filename", path)
            try:
                before = None if f.get("status") == "added" else read_text(repo, old_path, base, token)
                after = None if f.get("status") == "removed" else read_text(repo, path, head, token)
            except ApiError as e:
                if "too large" not in str(e):
                    raise
                unread.append(path)
                continue
            sources[path] = (before, after)

        def heads(part=part):
            if not tree:
                tree.extend(get(f"/repos/{repo}/git/trees/{head}?recursive=1", token)["tree"])
            paths = [t["path"] for t in tree if t["type"] == "blob" and part.watches(t["path"])]
            return {p: read_text(repo, p, head, token) or "" for p in paths}

        found, not_parsed = part.delta(sources, heads)
        items += found
        unread += not_parsed
    changelog = read_text(repo, config.changelog, head, token)
    return {
        "items": items,
        "unread": unread,
        "breaking_entry": contract_delta.breaking_entry(changelog),
    }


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
        "base_sha": pr["base"]["sha"],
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
    reviews = get_all(f"/repos/{args.repo}/pulls/{args.pr}/reviews", token)
    edited = edited_after_approval(args.repo, args.pr, info["head_sha"], token, reviews)
    info["approval"] = latest_approval(reviews, info["head_sha"])
    return info, files, commits, checks, edited


def collect_contract(args, info, files, config, token):
    return read_contract(args.repo, info, files, config, token)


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
        contract = collect_contract(args, info, files, config, token)
    except Exception as e:  # reported as an error, never as a pass
        print(f"The evidence couldn't be computed for #{args.pr}: {e}", file=sys.stderr)
        return 2
    r = compute(info, files, commits, checks, config, edited, contract, info.get("approval"))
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
