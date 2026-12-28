#!/usr/bin/env python3
"""Compare the IoT platform's repositories: which version of each other they
pin, which standard files they have, and whether the workflows they copied
from here are still the same.

    compare.py              # the clones beside this one; 0 aligned, 1 differ, 2 error
    compare.py --dir DIR    # the clones in DIR

It reads each clone's origin/main as last fetched, so run `git fetch` in
them first. It changes nothing and uses no network. Only the standard
library.
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

MAIN = "origin/main"
CLIENT, GATEWAY, DEMO = "lean-c-iot-client", "lean-iot-gateway", "lean-iot-cloud-demo"
HARNESS, LAB, PROCESS = "tiny-test-harness", "tls-handshake-lab", "dev-process"
REPOS = [CLIENT, GATEWAY, DEMO, HARNESS, LAB, PROCESS]
PROJECTS = [r for r in REPOS if r != PROCESS]

COMMIT = r"([0-9a-f]{40,64})"
# What is pinned: whose it is, the paths that matter in it (none: its latest
# release does), and in which file each project has it, after which text.
PINS = {
    "evidence tool": (PROCESS, ["evidence/compute", "evidence/*.py"], {
        r: (".github/workflows/evidence.yml", r"dev-process/evidence/compute@" + COMMIT) for r in PROJECTS}),
    "settings watcher": (PROCESS, ["settings/compare", "settings/*.py"], {
        r: (".github/workflows/settings.yml", r"dev-process/settings/compare@" + COMMIT) for r in PROJECTS}),
    HARNESS: (HARNESS, None, {
        CLIENT: ("Containerfile", r"HARNESS_COMMIT=" + COMMIT),
        GATEWAY: ("Containerfile", r"tiny-test-harness/archive/" + COMMIT),
        LAB: ("scripts/setup.sh", r"(?m)^harness=" + COMMIT)}),
    CLIENT: (CLIENT, None, {
        GATEWAY: ("scripts/check.sh", r"(?m)^client=" + COMMIT),
        DEMO: ("device/Containerfile", r"LEAN_REF=(v[\d.]+|[0-9a-f]{40,64})")}),
}

FILES = ["README.md", "LICENSE", "CLAUDE.md", "SECURITY.md", "CONTRIBUTING.md", "CHANGELOG.md", ".github/dependabot.yml",
         ".github/settings-expected.json", ".github/evidence.toml"]
# What a repository goes without on purpose, and why.
WITHOUT = {
    (PROCESS, "CONTRIBUTING.md"): "its README and CLAUDE.md say how it changes",
    (PROCESS, "CHANGELOG.md"): "it has no releases: projects pin its commits",
    (PROCESS, ".github/evidence.toml"): "the pack doesn't run on its own repository",
}

# The workflows that each project copies from here, and what may differ in a copy.
COPIES = {
    ".github/workflows/evidence.yml": "evidence/workflow.yml",
    ".github/workflows/evidence-trigger.yml": "evidence/trigger.yml",
    ".github/workflows/settings.yml": "settings/workflow.yml",
}
OWN = [(r"(mmikki/dev-process/[\w/]+)@\S+.*", r"\1"), (r"workflows: \[evidence-trigger, .*", "workflows: [evidence-trigger, CI]")]


class Clone:
    """One repository's main, as last fetched."""

    def __init__(self, path):
        self.path = path

    def git(self, *args):
        """The command's output, or None if it fails."""
        done = subprocess.run(["git", "-C", str(self.path), *args], capture_output=True, text=True, errors="replace")
        return done.stdout if done.returncode == 0 else None

    def read(self, file):
        return self.git("show", f"{MAIN}:{file}")

    def commit(self, ref):
        out = self.git("rev-parse", "--verify", "--quiet", "--end-of-options", ref + "^{commit}")
        return out and out.strip()

    def name(self, commit):
        """A commit for people: its release, or how far after one it is, or its short ID and date."""
        described = self.git("describe", "--tags", "--match", "v*", commit)
        return described.strip() if described else self.git("log", "-1", "--format=%h of %cs", commit).strip()

    def found(self, pattern, *paths):
        """Each distinct match of a pattern in main's files."""
        out = self.git("grep", "-hoP", "-e", pattern, MAIN, "--", *paths)
        return sorted(set((out or "").split("\n")) - {""})


def newest(owner, paths):
    """The commit that a pin should have: the last to change these paths, or the latest release."""
    if paths:
        return owner.git("log", "-1", "--format=%H", MAIN, "--", *paths).strip()
    tag = owner.git("describe", "--tags", "--abbrev=0", "--match", "v*", MAIN)
    return owner.commit(tag.strip()) if tag else None


def compare_pins(clones, say, differ):
    for what, (owner_name, paths, where) in PINS.items():
        owner = clones[owner_name]
        latest = newest(owner, paths)
        if latest is None:
            differ(f"{what}: {owner_name} has no release to compare with")
            continue
        say(f"\n{what}, newest {owner.name(latest)}")
        for repo, (file, pattern) in where.items():
            found = re.search(pattern, clones[repo].read(file) or "")
            commit = found and owner.commit(found[1])
            if not commit:
                say(f"  {repo:<20} ?")
                differ(f"{what}: {repo}'s pin isn't found in {file}, or its commit isn't in {owner_name}'s clone")
                continue
            # A later commit that changed nothing in the tool is as good.
            same = commit == latest if paths is None else owner.git("diff", "--quiet", commit, latest, "--", *paths) is not None
            say(f"  {repo:<20} {owner.name(commit)}{'' if same else '  <- differs'}")
            if not same:
                differ(f"{what}: {repo} has {owner.name(commit)}, the newest is {owner.name(latest)}")


def compare_tools(clones, say, differ):
    """ruff's version, and the commit of each GitHub action."""
    say("\nruff")
    # Not in this repository, which doesn't use it: its tests name made-up versions.
    versions = {r: clones[r].found(r"\bruff==\K[\d.]*\d", ":!*.md") for r in PROJECTS}
    for repo, found in versions.items():
        if found:
            say(f"  {repo:<20} {', '.join(found)}")
    if len({v for found in versions.values() for v in found}) > 1:
        differ("ruff: " + ", ".join(f"{r} {'/'.join(v)}" for r, v in versions.items() if v))
    users = {}
    for repo in REPOS:
        for used in clones[repo].found(r"uses:\s*\K(?!mmikki/|\./)[^\s@]+@\S+", ".github/workflows"):
            action, _, ref = used.partition("@")
            users.setdefault(action, {}).setdefault(ref, []).append(repo)
    say("\nGitHub actions")
    for action, refs in sorted(users.items()):
        for ref, repos in refs.items():
            say(f"  {action + '@' + ref[:12]:<38} {', '.join(repos)}")
            if not re.fullmatch(COMMIT, ref):
                differ(f"{action}: {', '.join(repos)} pin it by the name {ref}, which can move, not by a commit")
        if len(refs) > 1:
            differ(f"{action}: " + "; ".join(f"{ref[:12]} in {', '.join(repos)}" for ref, repos in refs.items()))


def compare_files(clones, say, differ):
    say("\nStandard files")
    for repo in REPOS:
        missing = [f for f in FILES if clones[repo].read(f) is None]
        for file in missing:
            if (repo, file) not in WITHOUT:
                differ(f"{repo} has no {file}")
        notes = [f + (f" ({WITHOUT[repo, f]})" if (repo, f) in WITHOUT else "  <- missing") for f in missing]
        say(f"  {repo:<20} {'all' if not notes else 'without ' + '; '.join(notes)}")


def same_but_own(text):
    for pattern, kept in OWN:
        text = re.sub(pattern, kept, text)
    return text


def compare_copies(clones, say, differ):
    say("\nWorkflows copied from dev-process")
    for copy, original in COPIES.items():
        want = same_but_own(clones[PROCESS].read(original) or "")
        others = [r for r in PROJECTS if same_but_own(clones[r].read(copy) or "") != want]
        say(f"  {copy.rpartition('/')[2]:<20} {'the same in all' if not others else 'differs in ' + ', '.join(others)}")
        for repo in others:
            differ(f"{repo}'s {copy} isn't dev-process's {original}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Compare the IoT platform's repositories.")
    parser.add_argument("--dir", type=Path, default=Path(__file__).resolve().parents[2], help="where the clones are")
    clones = {r: Clone(parser.parse_args(argv).dir / r) for r in REPOS}
    lost = [r for r in REPOS if clones[r].commit(MAIN) is None]
    if lost:
        print(f"no clone with {MAIN}: {', '.join(str(clones[r].path) for r in lost)}", file=sys.stderr)
        return 2
    differences = []
    for compare in (compare_pins, compare_tools, compare_files, compare_copies):
        compare(clones, print, differences.append)
    print("\nAligned." if not differences else f"\n{len(differences)} to align:")
    for difference in differences:
        print(f"- {difference}")
    return 1 if differences else 0


if __name__ == "__main__":
    sys.exit(main())
