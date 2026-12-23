"""The evidence pack, without GitHub: made-up changes for compute(), and a
dict of paths and answers in place of the API for main()."""

import contextlib
import copy
import io
import json
import os
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "evidence"))
import pack  # noqa: E402

CONFIG = pack.Config(
    tomllib.loads(
        """
[areas.process]
paths = [".github/**", "scripts/check.sh"]
markers = ["process"]

[areas.proxy]
paths = ["src/proxy*.py"]
markers = ["sensitive"]

[areas.core]
paths = ["src/**"]

[areas.tests]
paths = ["tests/**"]

[areas.docs]
paths = ["docs/**", "*.md"]
markers = ["docs"]

[cant_test]
"real boards" = ["src/board.py"]
"""
    )
)

GOOD_BODY = """Intent: a plan, section 1
Areas: core, tests

What changed.

## Explanation

Nothing to explain.

Blind spots: none
"""


def pr(body=GOOD_BODY, author="mmikki-agent"):
    return {"number": 5, "head_sha": "abcdef0123456789", "author": author, "body": body}


def files(*paths):
    return [{"filename": p, "additions": 3, "deletions": 1} for p in paths]


COMMITS = [{"sha": "abcdef0123456789", "message": "A change\n\nIts body."}]
GREEN = [{"name": "check", "state": "success"}]


def compute(body=GOOD_BODY, paths=("src/core.py", "tests/test_core.py"), checks=GREEN, author="mmikki-agent"):
    return pack.compute(pr(body, author), files(*paths), COMMITS, checks, CONFIG)


def ids(r):
    return [f["id"] for f in r["flags"]]


def body_explaining(*flag_ids, areas="core, tests"):
    lines = [f"- {i}: because." for i in flag_ids]
    return f"Intent: a plan\nAreas: {areas}\n\n## Explanation\n\n" + "\n".join(lines) + "\n"


class Areas(unittest.TestCase):
    def test_the_first_matching_area_wins(self):
        self.assertEqual(CONFIG.area_of("src/proxy_tcp.py"), "proxy")
        self.assertEqual(CONFIG.area_of("src/deep/core.py"), "core")

    def test_a_single_star_stays_in_its_directory(self):
        self.assertEqual(CONFIG.area_of("README.md"), "docs")
        self.assertIsNone(CONFIG.area_of("sub/README.md"))

    def test_an_unknown_marker_is_refused(self):
        with self.assertRaises(ValueError):
            pack.Config({"areas": {"x": {"paths": ["x"], "markers": ["secret"]}}})


class Flags(unittest.TestCase):
    def test_a_change_within_its_plan_raises_none_and_passes(self):
        r = compute()
        self.assertEqual(ids(r), [])
        self.assertTrue(r["passes"])
        self.assertEqual(r["tier"], "normal")

    def test_no_intent_is_red_and_fails(self):
        r = compute(body="Fixes things.\n\n## Explanation\n\n- I2: none.")
        self.assertIn("I1", ids(r))
        self.assertFalse(r["passes"])
        self.assertIn("I1", r["fails_on"])

    def test_an_empty_description_fails(self):
        r = compute(body="")
        self.assertEqual(ids(r)[:2], ["I1", "I2"])
        self.assertFalse(r["passes"])

    def test_the_intent_must_be_the_first_line(self):
        r = compute(body="Hello\nIntent: a plan\nAreas: core, tests\n")
        self.assertIn("I1", ids(r))

    def test_no_areas_named_is_amber(self):
        r = compute(body="Intent: a plan\n\n## Explanation\n\n- I2: the plan named none.\n")
        self.assertEqual(ids(r), ["I2"])
        self.assertTrue(r["passes"])
        self.assertIn("outside the plan: unknown", pack.render(r))

    def test_an_area_outside_the_plan_is_amber(self):
        r = compute(paths=("src/core.py", "docs/a.md"))
        self.assertEqual(ids(r), ["I3", "E1"])
        self.assertEqual(r["outside_plan"], ["docs"])

    def test_a_path_in_no_area_is_amber(self):
        r = compute(paths=("src/core.py", "odd/file"), body=body_explaining("A1"))
        self.assertEqual(ids(r), ["A1"])
        self.assertEqual(r["unmapped"], ["odd/file"])
        self.assertIn("`odd/file`", pack.render(r))

    def test_a_process_area_is_amber_and_the_tier_is_process(self):
        r = compute(paths=(".github/workflows/ci.yml",), body=body_explaining("P1", "I3"))
        self.assertEqual(ids(r), ["I3", "P1"])
        self.assertEqual(r["tier"], "process")

    def test_a_sensitive_area_is_amber_and_the_tier_is_high(self):
        r = compute(paths=("src/proxy_tcp.py",), body=body_explaining("I3", "S1"))
        self.assertEqual(ids(r), ["I3", "S1"])
        self.assertEqual(r["tier"], "high")

    def test_process_outranks_sensitive(self):
        r = compute(paths=("src/proxy_tcp.py", "scripts/check.sh"))
        self.assertEqual(r["tier"], "process")

    def test_documents_only_are_low(self):
        r = compute(paths=("docs/a.md", "README.md"), body=body_explaining(areas="docs"))
        self.assertEqual(r["tier"], "low")

    def test_tests_are_not_low(self):
        r = compute(paths=("tests/t.py",), body=body_explaining(areas="tests"))
        self.assertEqual(r["tier"], "normal")

    def test_a_failed_check_is_red_but_can_be_explained(self):
        checks = [{"name": "check", "state": "failure"}]
        r = compute(checks=checks)
        self.assertEqual(ids(r), ["V1", "E1"])
        self.assertEqual(r["gates"], "red")
        r = compute(checks=checks, body=body_explaining("V1"))
        self.assertEqual(ids(r), ["V1"])
        self.assertTrue(r["passes"])

    def test_an_unfinished_check_needs_no_explanation(self):
        r = compute(checks=[{"name": "check", "state": "pending"}, {"name": "emqx", "state": "missing"}])
        self.assertEqual(ids(r), ["V2"])
        self.assertTrue(r["passes"])
        self.assertEqual(r["gates"], "amber")

    def test_no_required_checks_is_shown_as_none(self):
        r = compute(checks=[])
        self.assertEqual(r["gates"], "none")
        self.assertIn("No required checks", pack.render(r))

    def test_what_ci_cannot_test_is_amber(self):
        r = compute(paths=("src/board.py",), body=body_explaining("V3", areas="core"))
        self.assertEqual(ids(r), ["V3"])
        self.assertEqual(r["cant_test"], {"real boards": ["src/board.py"]})

    def test_each_unexplained_flag_is_named(self):
        r = compute(paths=("src/proxy_tcp.py", "odd/file"), body=body_explaining("A1"))
        self.assertEqual(ids(r), ["I3", "A1", "S1", "E1"])
        self.assertIn("I3, S1", r["flags"][-1]["text"])
        self.assertEqual(r["explained"], ["A1"])

    def test_a_flag_named_outside_the_explanation_does_not_count(self):
        body = "Intent: a plan\nAreas: core, tests\n\nS1 is fine.\n\n## Explanation\n\nnothing\n\n## Other\n\n- S1: x"
        r = compute(paths=("src/proxy_tcp.py",), body=body)
        self.assertIn("E1", ids(r))

    def test_windows_line_ends_are_read(self):
        r = compute(body=GOOD_BODY.replace("\n", "\r\n"))
        self.assertEqual(ids(r), [])


class Dependabot(unittest.TestCase):
    def test_a_dependency_update_is_process_tier_and_needs_no_intent(self):
        r = compute(body="Bumps actions/checkout from 6 to 7.", paths=(".github/workflows/ci.yml",), author="dependabot[bot]")
        self.assertEqual(ids(r), ["P1"])
        self.assertEqual(r["tier"], "process")
        self.assertTrue(r["passes"])
        self.assertIn("dependency update", r["intent"])


class Rendering(unittest.TestCase):
    def test_the_card_comes_first_with_the_mark(self):
        text = pack.render(compute())
        self.assertTrue(text.startswith(pack.MARK + "\n### Evidence for abcdef0 · risk: **normal**"))
        self.assertIn("🟢 gates 1/1", text)
        self.assertIn("✅ passes", text)

    def test_text_from_the_pull_request_cannot_break_out(self):
        body = "Intent: a | b <script>\nAreas: core, tests\n"
        text = pack.render(compute(body=body))
        self.assertIn("a \\| b &lt;script>", text)
        self.assertNotIn("<script>", text)

    def test_an_edit_after_approval_is_shown(self):
        r = pack.compute(pr(), files("src/core.py"), COMMITS, GREEN, CONFIG, edited_after_approval=True)
        self.assertIn("edited after the approval", pack.render(r))

    def test_a_change_too_big_to_list_is_shown(self):
        r = pack.compute(pr(), files(*[f"src/f{i}.py" for i in range(pack.MAX_FILES)]), COMMITS, GREEN, CONFIG)
        self.assertTrue(r["files_incomplete"])
        self.assertIn("incomplete", pack.render(r))

    def test_the_status_says_what_fails(self):
        self.assertIn("fails on I1", pack.status_description(compute(body="")))
        self.assertIn("normal risk", pack.status_description(compute()))


# The gate log (section 15.1)

GATES_TOML = r"""
[areas.tests]
paths = ["tests/**"]

[areas.scripts]
paths = ["scripts/**"]
markers = ["process"]

[[gates]]
id = "G1"
paths = ["tests/**.py"]
removed = '^\s*def\s+(test_\w+)'
renames = true

[[gates]]
id = "G2"
paths = ["tests/**.py"]
added = 'pytest\.mark\.(?:skip|xfail)\b'

[[gates]]
id = "G3"
paths = ["scripts/check_coverage.py"]
lowered = '^(TARGET)\s*=\s*([\d.]+)'

[[gates]]
id = "G4"
paths = ["tests/**.py"]
added = '#\s*noqa\b[:\w, ]*'

[[gates]]
id = "G6"
paths = ["scripts/check.sh"]
removed = 'steps="\$steps ([\w ]+)"'
words = true

[[gates]]
id = "G6"
paths = [".github/workflows/*.yml"]
removed = '^  ([a-z][\w-]*):\s*$'
"""
GATES = pack.Config(tomllib.loads(GATES_TOML))


def patched(path, patch):
    added = sum(line.startswith("+") for line in patch.split("\n"))
    removed = sum(line.startswith("-") for line in patch.split("\n"))
    return {"filename": path, "additions": added, "deletions": removed, "patch": patch}


def gated(*changed, body=None):
    explain = body or "Intent: a plan\nAreas: tests, scripts\n"
    return pack.compute(pr(explain), list(changed), COMMITS, GREEN, GATES)


def weaker(r):
    return [(i["id"], i["name"], i["where"]) for i in r["gate_log"]["weaker"]]


def stronger(r):
    return [(i["id"], i["name"]) for i in r["gate_log"]["stronger"]]


class GateLog(unittest.TestCase):
    def test_lines_are_numbered_in_the_old_and_the_new_file(self):
        patch = "@@ -10,3 +20,3 @@ def f():\n a\n-b\n+c\n d"
        self.assertEqual(
            [(s, n, t) for s, n, t, _ in pack.diff_lines(patch)],
            [("-", 11, "b"), ("+", 21, "c")],
        )

    def test_a_test_removed_is_red_with_its_file_and_line(self):
        r = gated(patched("tests/test_a.py", "@@ -5,4 +5,0 @@\n-def test_one():\n-    assert f()\n-\n-"))
        self.assertEqual(weaker(r), [("G1", "test_one", "tests/test_a.py:5")])
        g1 = next(f for f in r["flags"] if f["id"] == "G1")
        self.assertEqual(g1["light"], pack.RED)
        self.assertIn("`test_one` at tests/test_a.py:5", g1["text"])
        self.assertEqual(r["gates"], pack.RED)

    def test_a_match_is_named_by_the_group_that_took_part(self):
        gate = {"id": "G4", "paths": ["**"], "added": r"suppress=(\S+)|(NOLINT)|noqa"}
        line = "suppress=a NOLINT noqa"
        self.assertEqual(pack.Gate(gate).matches(line), [("a", None), ("NOLINT", None), ("noqa", None)])
        self.assertEqual(pack.Gate({**gate, "words": True}).matches(line), pack.Gate(gate).matches(line))

    def test_a_red_gate_flag_needs_the_explanation(self):
        change = patched("tests/test_a.py", "@@ -5,1 +5,0 @@\n-def test_one():")
        self.assertIn("E1", ids(gated(change)))
        r = gated(change, body="Intent: a plan\nAreas: tests\n\n## Explanation\n\n- G1: it moved to b.\n")
        self.assertNotIn("E1", ids(r))
        self.assertTrue(r["passes"])

    def test_a_test_added_is_stronger_and_raises_no_flag(self):
        r = gated(patched("tests/test_a.py", "@@ -5,0 +5,2 @@\n+def test_two():\n+    assert g()"))
        self.assertEqual(stronger(r), [("G1", "test_two")])
        self.assertEqual(ids(r), [])
        self.assertEqual(r["gates"], "green")

    def test_a_test_moved_between_files_is_neither(self):
        r = gated(
            patched("tests/test_a.py", "@@ -5,1 +5,0 @@\n-def test_one():"),
            patched("tests/test_b.py", "@@ -1,0 +1,1 @@\n+def test_one():"),
        )
        self.assertEqual(weaker(r) + stronger(r), [])

    def test_a_test_renamed_in_place_is_a_rename(self):
        r = gated(patched("tests/test_a.py", "@@ -5,2 +5,2 @@\n-def test_old():\n+def test_new():\n     pass"))
        self.assertEqual(weaker(r) + stronger(r), [])
        self.assertEqual([(i["name"], i["detail"]) for i in r["gate_log"]["renamed"]], [("test_new", "was `test_old`")])
        self.assertIn("Renamed (1)", pack.render(r))

    def test_several_renamed_in_one_block_pair_in_order_and_the_rest_count(self):
        patch = (
            "@@ -5,4 +5,5 @@\n"
            "-def test_a():\n-def test_b():\n"
            "+def test_a2():\n+def test_b2():\n+def test_c():\n"
            " pass"
        )
        r = gated(patched("tests/test_a.py", patch))
        self.assertEqual([(i["name"], i["detail"]) for i in r["gate_log"]["renamed"]], [
            ("test_a2", "was `test_a`"),
            ("test_b2", "was `test_b`"),
        ])
        self.assertEqual(weaker(r), [])
        self.assertEqual(stronger(r), [("G1", "test_c")])

    def test_a_name_on_both_sides_of_a_block_only_moved(self):
        patch = "@@ -5,2 +5,2 @@\n-def test_a():\n-def test_b():\n+def test_b():\n+def test_a():"
        r = gated(patched("tests/test_a.py", patch))
        self.assertEqual(weaker(r) + stronger(r) + r["gate_log"]["renamed"], [])

    def test_a_rename_needs_the_same_block_of_changes(self):
        patch = "@@ -5,3 +5,3 @@\n-def test_old():\n     pass\n+def test_new():"
        r = gated(patched("tests/test_a.py", patch))
        self.assertEqual(weaker(r), [("G1", "test_old", "tests/test_a.py:5")])

    def test_a_skip_added_is_red_and_removed_is_stronger(self):
        r = gated(patched("tests/test_a.py", "@@ -1,0 +1,1 @@\n+@pytest.mark.skip(reason='flaky')"))
        self.assertEqual(weaker(r), [("G2", "pytest.mark.skip", "tests/test_a.py:1")])
        r = gated(patched("tests/test_a.py", "@@ -1,1 +1,0 @@\n-@pytest.mark.xfail"))
        self.assertEqual(stronger(r), [("G2", "pytest.mark.xfail")])

    def test_a_floor_lowered_is_red_and_raised_is_stronger(self):
        r = gated(patched("scripts/check_coverage.py", "@@ -1,1 +1,1 @@\n-TARGET = 90.0\n+TARGET = 85"))
        self.assertEqual(weaker(r), [("G3", "TARGET", "scripts/check_coverage.py:1")])
        self.assertIn("`TARGET` 90 → 85", next(f["text"] for f in r["flags"] if f["id"] == "G3"))
        r = gated(patched("scripts/check_coverage.py", "@@ -1,1 +1,1 @@\n-TARGET = 90.0\n+TARGET = 92"))
        self.assertEqual(stronger(r), [("G3", "TARGET")])

    def test_a_suppression_moved_with_its_line_is_neither(self):
        patch = "@@ -3,1 +3,1 @@\n-import x  # noqa: E402\n+import x as y  # noqa: E402"
        r = gated(patched("tests/test_a.py", patch))
        self.assertEqual(weaker(r) + stronger(r), [])

    def test_a_suppression_added_is_red(self):
        r = gated(patched("tests/test_a.py", "@@ -3,1 +3,1 @@\n-import x\n+import x  # noqa: F401"))
        self.assertEqual(weaker(r), [("G4", "# noqa: F401", "tests/test_a.py:3")])

    def test_a_step_taken_out_of_a_list_is_a_check_removed(self):
        patch = '@@ -9,1 +9,1 @@\n-        ci) steps="$steps lint types unit"\n+        ci) steps="$steps lint unit"'
        r = gated(patched("scripts/check.sh", patch))
        self.assertEqual(weaker(r), [("G6", "types", "scripts/check.sh:9")])

    def test_a_trigger_swapped_for_another_is_not_a_rename(self):
        patch = "@@ -3,2 +3,2 @@\n-  pull_request:\n+  workflow_dispatch:\n     branches: [main]"
        r = gated(patched(".github/workflows/ci.yml", patch))
        self.assertEqual(weaker(r), [("G6", "pull_request", ".github/workflows/ci.yml:3")])

    def test_a_file_without_a_diff_is_amber_not_read(self):
        r = gated({"filename": "tests/test_big.py", "additions": 9000, "deletions": 10})
        self.assertEqual(r["gate_log"]["unread"], ["tests/test_big.py"])
        self.assertIn("G7", ids(r))
        self.assertEqual(r["gates"], pack.AMBER)

    def test_an_unwatched_file_and_a_rename_without_changes_are_quiet(self):
        r = gated(
            {"filename": "tests/test_moved.py", "additions": 0, "deletions": 0},
            patched("src/a.py", "@@ -1,1 +1,0 @@\n-def test_x():"),
        )
        self.assertEqual(r["gate_log"]["unread"], [])
        self.assertEqual(weaker(r), [])

    def test_the_card_and_the_section_show_both_ways(self):
        r = gated(
            patched("tests/test_a.py", "@@ -5,1 +5,0 @@\n-def test_one():"),
            patched("tests/test_b.py", "@@ -1,0 +1,2 @@\n+def test_two():\n+def test_three():"),
        )
        text = pack.render(r)
        self.assertIn("🔴 gates 1/1, 1 weaker, 2 stronger", text)
        self.assertIn("<summary>Gate log</summary>", text)
        self.assertIn("🔴 G1 A test removed (1): `test_one` (tests/test_a.py:5)", text)
        self.assertIn("🟢 G1 A test added (2)", text)

    def test_without_rules_there_is_no_gate_log(self):
        text = pack.render(compute())
        self.assertNotIn("Gate log", text)
        self.assertIn("🟢 gates 1/1 ·", text)

    def test_a_bad_rule_is_refused(self):
        bad = [
            {"id": "G9", "paths": ["x"], "added": "x"},
            {"id": "G1", "paths": ["x"]},
            {"id": "G1", "paths": ["x"], "added": "x", "removed": "y"},
            {"id": "G3", "paths": ["x"], "lowered": "(x)"},
            {"id": "G1", "paths": ["x"], "added": "x", "renames": True},
        ]
        for rule in bad:
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                pack.Config({"gates": [rule]})



# Decision D: the acknowledgement (section 15.4)

LOWERED = patched("scripts/check_coverage.py", "@@ -1,1 +1,1 @@\n-TARGET = 90.0\n+TARGET = 85")
EXPLAINED = "Intent: a plan\nAreas: scripts\n\n## Explanation\n\n- P1: the floor.\n- G3: lowered on purpose.\n"


def approval(body, association="OWNER", login="owner"):
    return {"login": login, "association": association, "body": body}


def acked(approved=None, changed=(LOWERED,), body=EXPLAINED):
    return pack.compute(pr(body), list(changed), COMMITS, GREEN, GATES, approval=approved)


class Acknowledgement(unittest.TestCase):
    def test_a_red_gate_in_the_process_tier_awaits_the_ack(self):
        r = acked()
        self.assertEqual(r["tier"], "process")
        self.assertIn("D1", ids(r))
        self.assertEqual(r["fails_on"], ["D1"])
        self.assertIn("Approve with `ack G3`", next(f["text"] for f in r["flags"] if f["id"] == "D1"))
        self.assertIn("approve with `ack G3`", pack.render(r))
        self.assertIn("awaits the approval with `ack G3`", pack.status_description(r))

    def test_the_owners_approval_naming_it_passes(self):
        r = acked(approval("Looks right.\n\nack G3"))
        self.assertNotIn("D1", ids(r))
        self.assertTrue(r["passes"])
        self.assertIn("Acknowledged by owner: G3.", pack.render(r))

    def test_the_ack_is_read_loosely(self):
        for body in ("ACK: g3", "ack G3, C2", "fine; Ack g3 g1", "ack G1,G3"):
            with self.subTest(body=body):
                self.assertTrue(acked(approval(body))["passes"])

    def test_an_approval_that_does_not_name_it_fails_and_says_so(self):
        r = acked(approval("ack G1"))
        self.assertEqual(r["fails_on"], ["D1"])
        self.assertIn("The approval by owner doesn't name: G3", next(f["text"] for f in r["flags"] if f["id"] == "D1"))
        self.assertFalse(acked(approval("LGTM, acknowledged G3"))["passes"])

    def test_only_the_owners_association_can_acknowledge(self):
        r = acked(approval("ack G3", association="COLLABORATOR", login="mmikki-agent"))
        self.assertEqual(r["fails_on"], ["D1"])
        self.assertIn("Not yet approved", next(f["text"] for f in r["flags"] if f["id"] == "D1"))

    def test_who_can_acknowledge_comes_from_the_adapter(self):
        config = pack.Config({**tomllib.loads(GATES_TOML), "ack": {"by": ["MEMBER"]}})
        r = pack.compute(pr(EXPLAINED), [LOWERED], COMMITS, GREEN, config, approval=approval("ack G3", "MEMBER"))
        self.assertTrue(r["passes"])
        r = pack.compute(pr(EXPLAINED), [LOWERED], COMMITS, GREEN, config, approval=approval("ack G3"))
        self.assertFalse(r["passes"])

    def test_outside_the_process_tier_a_red_gate_needs_only_the_explanation(self):
        removed = patched("tests/test_a.py", "@@ -5,1 +5,0 @@\n-def test_one():")
        body = "Intent: a plan\nAreas: tests\n\n## Explanation\n\n- G1: moved.\n"
        r = acked(changed=(removed,), body=body)
        self.assertEqual(r["tier"], "normal")
        self.assertNotIn("D1", ids(r))
        self.assertTrue(r["passes"])

    def test_a_process_change_without_red_flags_needs_no_ack(self):
        raised = patched("scripts/check_coverage.py", "@@ -1,1 +1,1 @@\n-TARGET = 90.0\n+TARGET = 92")
        r = acked(changed=(raised,), body="Intent: a plan\nAreas: scripts\n\n## Explanation\n\n- P1: raised.\n")
        self.assertEqual(r["ack"]["needed"], [])
        self.assertTrue(r["passes"])
        self.assertNotIn("🔏", pack.render(r))

    def test_d1_needs_no_explanation(self):
        self.assertNotIn("E1", ids(acked()))


class LatestApproval(unittest.TestCase):
    def review(self, state, sha, at, body="", association="OWNER"):
        return {"state": state, "commit_id": sha, "submitted_at": at, "body": body,
                "user": {"login": "owner"}, "author_association": association}

    def test_the_latest_approval_of_the_head_commit_counts(self):
        reviews = [
            self.review("APPROVED", "head", "2026-12-20T10:00:00Z", "ack G3"),
            self.review("APPROVED", "head", "2026-12-20T11:00:00Z", "ok"),
            self.review("APPROVED", "old", "2026-12-20T12:00:00Z", "ack G1"),
            self.review("COMMENTED", "head", "2026-12-20T13:00:00Z", "ack G2"),
        ]
        self.assertEqual(pack.latest_approval(reviews, "head"), {"login": "owner", "association": "OWNER", "body": "ok"})

    def test_none_without_an_approval_of_the_head(self):
        self.assertIsNone(pack.latest_approval([self.review("APPROVED", "old", "1")], "head"))

# main() against a fake API

REPO = "owner/project"


def api(body=GOOD_BODY, comments=(), reviews=(), edited=None):
    return {
        f"/repos/{REPO}/pulls/5": {
            "number": 5,
            "head": {"sha": "abcdef0123456789"},
            "base": {"ref": "main", "sha": "base000000000000"},
            "user": {"login": "mmikki-agent"},
            "body": body,
        },
        f"/repos/{REPO}/pulls/5/files?per_page=100&page=1": files("src/core.py"),
        f"/repos/{REPO}/pulls/5/commits?per_page=100&page=1": [
            {"sha": "abcdef0123456789", "commit": {"message": "A change"}}
        ],
        f"/repos/{REPO}/rules/branches/main": [
            {"type": "pull_request"},
            {
                "type": "required_status_checks",
                "parameters": {"required_status_checks": [{"context": "check"}, {"context": "evidence"}]},
            },
        ],
        f"/repos/{REPO}/commits/abcdef0123456789/check-runs?per_page=100": {
            "check_runs": [{"name": "check", "status": "completed", "conclusion": "success", "started_at": "1"}]
        },
        f"/repos/{REPO}/commits/abcdef0123456789/status": {"statuses": []},
        f"/repos/{REPO}/pulls/5/reviews?per_page=100&page=1": list(reviews),
        "graphql": {"data": {"repository": {"pullRequest": {"lastEditedAt": edited}}}},
        f"/repos/{REPO}/issues/5/comments?per_page=100&page=1": list(comments),
    }


def run(answers, *args):
    """main() against answers; returns the status, the output and the
    writes it made."""
    writes = []

    def request(method, path, token, body=None):
        if path == "/graphql":
            return copy.deepcopy(answers["graphql"])
        if method != "GET":
            writes.append((method, path, body))
            return {}
        if path not in answers:
            raise pack.ApiError(f"GET {path}: 404")
        return copy.deepcopy(answers[path])

    out, err = io.StringIO(), io.StringIO()
    argv = ["pack.py", "--repo", REPO, "--pr", "5", "--config-file", str(CONFIG_FILE), *args]
    with (
        mock.patch.object(pack, "request", request),
        mock.patch.object(sys, "argv", argv),
        mock.patch.dict(os.environ, {"GH_TOKEN": "t"}),
        contextlib.redirect_stdout(out),
        contextlib.redirect_stderr(err),
    ):
        status = pack.main()
    return status, out.getvalue() + err.getvalue(), writes


_dir = tempfile.TemporaryDirectory()
CONFIG_FILE = Path(_dir.name) / "evidence.toml"
CONFIG_FILE.write_text('[areas.core]\npaths = ["src/**"]\n\n[areas.tests]\npaths = ["tests/**"]\n')


def approved_review(sha):
    return {"state": "APPROVED", "commit_id": sha, "submitted_at": "2026-12-20T10:00:00Z", "user": {"login": "owner"}}


class Main(unittest.TestCase):
    def test_the_required_checks_come_from_the_rules_without_its_own(self):
        status, out, _ = run(api())
        self.assertEqual(status, 0, out)
        self.assertIn("🟢 check: success", out)
        self.assertNotIn("evidence: ", out)

    def test_a_failing_pack_exits_1(self):
        status, out, _ = run(api(body="no intent"))
        self.assertEqual(status, 1)

    def test_an_unreachable_pull_request_is_an_error_not_a_pass(self):
        answers = api()
        del answers[f"/repos/{REPO}/pulls/5"]
        status, out, _ = run(answers)
        self.assertEqual(status, 2)
        self.assertIn("couldn't be computed", out)

    def test_posting_adds_a_comment_and_the_status(self):
        status, _, writes = run(api(), "--post", "--run-url", "https://run")
        self.assertEqual([(m, p) for m, p, _ in writes], [
            ("POST", f"/repos/{REPO}/issues/5/comments"),
            ("POST", f"/repos/{REPO}/statuses/abcdef0123456789"),
        ])
        self.assertTrue(writes[0][2]["body"].startswith(pack.MARK))
        self.assertEqual(writes[1][2]["state"], "success")
        self.assertEqual(writes[1][2]["context"], "evidence")
        self.assertEqual(writes[1][2]["target_url"], "https://run")

    def test_posting_again_edits_its_own_comment_only(self):
        comments = [
            {"id": 1, "body": pack.MARK + " forged", "user": {"type": "User"}},
            {"id": 2, "body": pack.MARK + " old", "user": {"type": "Bot"}},
        ]
        _, _, writes = run(api(comments=comments), "--post")
        self.assertEqual(writes[0][:2], ("PATCH", f"/repos/{REPO}/issues/comments/2"))

    def test_a_failing_pack_posts_a_failing_status(self):
        _, _, writes = run(api(body=""), "--post")
        self.assertEqual(writes[1][2]["state"], "failure")
        self.assertIn("fails on I1", writes[1][2]["description"])

    def test_an_edit_after_the_approval_of_the_head_is_shown(self):
        approved = [approved_review("abcdef0123456789")]
        _, out, _ = run(api(reviews=approved, edited="2026-12-20T10:05:00Z"))
        self.assertIn("edited after the approval", out)

    def test_an_edit_before_the_approval_is_not(self):
        approved = [approved_review("abcdef0123456789")]
        _, out, _ = run(api(reviews=approved, edited="2026-12-20T09:55:00Z"))
        self.assertNotIn("edited after the approval", out)
        _, out, _ = run(api(reviews=approved, edited=None))
        self.assertNotIn("edited after the approval", out)

    def test_an_approval_of_an_older_commit_does_not_count(self):
        approved = [approved_review("0000000")]
        _, out, _ = run(api(reviews=approved, edited="2026-12-20T10:05:00Z"))
        self.assertNotIn("edited after the approval", out)

    def test_the_json_holds_the_pack(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "pack.json"
            run(api(), "--json", str(path))
            r = json.loads(path.read_text())
        self.assertEqual(r["pr"], 5)
        self.assertTrue(r["passes"])


if __name__ == "__main__":
    unittest.main()
