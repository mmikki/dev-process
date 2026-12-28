"""The comparison of the platform's repositories, on small ones made here."""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "alignment"))
import compare  # noqa: E402

CHECKOUT = "      - uses: actions/checkout@" + "a" * 40 + " # v7\n"


class Platform:
    """The six repositories, aligned, each a commit on origin/main."""

    def __init__(self, root):
        self.root = Path(root)
        self.env = {"PATH": os.environ["PATH"], "HOME": root, "GIT_CONFIG_NOSYSTEM": "1"}
        for name in ("AUTHOR", "COMMITTER"):
            self.env |= {f"GIT_{name}_NAME": "t", f"GIT_{name}_EMAIL": "t@example.com"}
        for repo in compare.REPOS:
            (self.root / repo).mkdir()
            self.git(repo, "init", "-q")
        tools = {p: (ROOT / p).read_text() for p in compare.COPIES.values()}
        tools |= {"evidence/pack.py": "1\n", "settings/watch_settings.py": "1\n"}
        self.tools = self.commit(compare.PROCESS, self.standard(compare.PROCESS) | tools)
        self.harness = self.release(compare.HARNESS, "v0.2.0", self.project(compare.HARNESS))
        self.client = self.release(compare.CLIENT, "v0.7.0", self.project(compare.CLIENT) | {
            "Containerfile": f"ARG HARNESS_COMMIT={self.harness}\n"})
        self.commit(compare.GATEWAY, self.project(compare.GATEWAY) | {
            "Containerfile": f"    https://github.com/mmikki/tiny-test-harness/archive/{self.harness}.tar.gz\n",
            "scripts/check.sh": f"client={self.client}   # 0.7.0\nruff==0.17.8 2>/dev/null\n"})
        self.commit(compare.DEMO, self.project(compare.DEMO) | {
            "device/Containerfile": "ARG LEAN_REF=v0.7.0\n", "scripts/check.sh": "ruff==0.17.8 && ruff check\n"})
        self.commit(compare.LAB, self.project(compare.LAB) | {"scripts/setup.sh": f"harness={self.harness}\n"})

    def git(self, repo, *args):
        return subprocess.run(["git", "-C", str(self.root / repo), *args], env=self.env, check=True, capture_output=True,
                              text=True).stdout.strip()

    def commit(self, repo, files):
        """Write these files, or remove those that are None, and commit: the new main."""
        for name, text in files.items():
            path = self.root / repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.unlink() if text is None else path.write_text(text)
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-qm", "x")
        self.git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        return self.git(repo, "rev-parse", "HEAD")

    def release(self, repo, tag, files):
        commit = self.commit(repo, files)
        self.git(repo, "tag", "-am", tag, tag)
        return commit

    def standard(self, repo):
        return {f: "x\n" for f in compare.FILES if (repo, f) not in compare.WITHOUT} | {".github/workflows/ci.yml": CHECKOUT}

    def project(self, repo):
        copies = {c: (ROOT / o).read_text().replace("COMMIT", self.tools) for c, o in compare.COPIES.items()}
        return self.standard(repo) | copies

    def compare(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = compare.main(["--dir", str(self.root)])
        return code, out.getvalue()


class Alignment(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.p = Platform(directory.name)

    def differs(self, *expected):
        """It ends with 1 and lists exactly these, each by a part of its line."""
        code, out = self.p.compare()
        listed = [line for line in out.splitlines() if line.startswith("- ")]
        self.assertEqual((code, len(listed)), (1, len(expected)), out)
        for part in expected:
            self.assertTrue(any(part in line for line in listed), f"{part!r} isn't in:\n{out}")

    def test_aligned(self):
        code, out = self.p.compare()
        self.assertEqual(code, 0, out)
        self.assertIn("Aligned.", out)

    def test_a_newer_tool(self):
        self.p.commit(compare.PROCESS, {"evidence/pack.py": "2\n"})
        self.differs(*(f"evidence tool: {r} has" for r in compare.PROJECTS))

    def test_a_later_commit_that_leaves_the_tools_alone(self):
        self.p.commit(compare.PROCESS, {"README.md": "new\n", "evidence/README.md": "new\n"})
        self.assertEqual(self.p.compare()[0], 0)

    def test_an_older_release_of_the_client(self):
        self.p.release(compare.CLIENT, "v0.8.0", {"README.md": "new\n"})
        self.differs("lean-iot-gateway has v0.7.0, the newest is v0.8.0", "lean-iot-cloud-demo has v0.7.0")

    def test_commits_after_a_release_are_not_a_release(self):
        self.p.commit(compare.CLIENT, {"README.md": "new\n"})
        self.assertEqual(self.p.compare()[0], 0)

    def test_a_pin_that_is_gone_or_unknown(self):
        self.p.commit(compare.LAB, {"scripts/setup.sh": "nothing\n"})
        self.p.commit(compare.CLIENT, {"Containerfile": f"ARG HARNESS_COMMIT={'b' * 40}\n"})
        self.differs("tls-handshake-lab's pin isn't found", "lean-c-iot-client's pin isn't found")

    def test_another_ruff(self):
        self.p.commit(compare.DEMO, {"scripts/check.sh": "ruff==0.15.0\n"})
        self.differs("ruff: lean-iot-gateway 0.17.8, lean-iot-cloud-demo 0.15.0")

    def test_versions_in_these_tests_are_not_a_pin(self):
        self.p.commit(compare.PROCESS, {"tests/test_alignment.py": "ruff==0.15.0\n"})
        self.assertEqual(self.p.compare()[0], 0)

    def test_an_action_by_name(self):
        self.p.commit(compare.HARNESS, {".github/workflows/ci.yml": "      - uses: actions/checkout@v7\n"})
        self.differs("tiny-test-harness pin it by the name v7", "actions/checkout: aaaaaaaaaaaa in")

    def test_a_missing_file(self):
        self.p.commit(compare.LAB, {"SECURITY.md": None})
        self.differs("tls-handshake-lab has no SECURITY.md")

    def test_a_changed_copy_but_not_its_own_ci_name(self):
        own = self.p.project(compare.GATEWAY)[".github/workflows/evidence.yml"]
        named = own.replace("workflows: [evidence-trigger, CI]", "workflows: [evidence-trigger, check]")
        self.assertNotEqual(own, named)
        self.p.commit(compare.GATEWAY, {".github/workflows/evidence.yml": named})
        self.assertEqual(self.p.compare()[0], 0)
        self.p.commit(compare.GATEWAY, {".github/workflows/evidence.yml": named.replace("statuses: write", "contents: write")})
        self.differs("lean-iot-gateway's .github/workflows/evidence.yml isn't")

    def test_a_missing_clone(self):
        self.p.git(compare.DEMO, "update-ref", "-d", "refs/remotes/origin/main")
        code, out = self.p.compare()
        self.assertEqual(code, 2)
        self.assertIn("lean-iot-cloud-demo", out)


if __name__ == "__main__":
    unittest.main()
