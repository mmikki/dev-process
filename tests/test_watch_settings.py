"""The watcher's comparison, without GitHub: the API is replaced by a dict
of paths and answers."""

import base64
import contextlib
import copy
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "settings"))
import watch_settings as ws  # noqa: E402

REPO = "owner/project"

API = {
    f"/repos/{REPO}": {
        "visibility": "public",
        "default_branch": "main",
        "archived": False,
        "allow_auto_merge": True,
        "allow_squash_merge": True,
        "allow_merge_commit": False,
        "allow_rebase_merge": False,
        "squash_merge_commit_title": "PR_TITLE",
        "squash_merge_commit_message": "PR_BODY",
        "delete_branch_on_merge": True,
    },
    f"/repos/{REPO}/private-vulnerability-reporting": {"enabled": True},
    f"/repos/{REPO}/collaborators?affiliation=all&per_page=100": [
        {"login": "owner", "role_name": "admin"},
        {"login": "agent", "role_name": "write"},
    ],
    f"/repos/{REPO}/rulesets?includes_parents=true": [{"id": 7}],
    f"/repos/{REPO}/rulesets/7": {
        "name": "Protect main",
        "source": REPO,
        "target": "branch",
        "enforcement": "active",
        "conditions": {"ref_name": {"exclude": [], "include": ["~DEFAULT_BRANCH"]}},
        "rules": [
            {"type": "deletion"},
            {"type": "pull_request", "parameters": {"required_approving_review_count": 1}},
            {
                "type": "required_status_checks",
                "parameters": {
                    "required_status_checks": [
                        {"context": "b", "integration_id": 15368},
                        {"context": "a", "integration_id": 15368},
                    ]
                },
            },
        ],
    },
}

EXPECTED = {
    "may_be_hidden": ["rulesets/Protect main/bypass_actors"],
    "repository": dict(API[f"/repos/{REPO}"]),
    "private_vulnerability_reporting": True,
    "collaborators": {"owner": "admin", "agent": "write"},
    "rulesets": {
        "Protect main": {
            "source": REPO,
            "target": "branch",
            "enforcement": "active",
            "conditions": {"ref_name": {"exclude": [], "include": ["~DEFAULT_BRANCH"]}},
            "bypass_actors": [],
            "rules": {
                "deletion": {},
                "pull_request": {"required_approving_review_count": 1},
                "required_status_checks": {"required_status_checks": ["a (app 15368)", "b (app 15368)"]},
            },
        }
    },
}


def fake_get(api):
    def get(path, token):
        if path not in api:
            raise ws.Hidden(path)
        return copy.deepcopy(api[path])

    return get


def run(api, expected=EXPECTED, *args):
    """main() against a fake API; returns the exit status and the output."""
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "expected.json"
        path.write_text(json.dumps(expected))
        out = io.StringIO()
        argv = ["watch_settings.py", "--repo", REPO, "--expected", str(path), *args]
        with (
            mock.patch.object(ws, "get", fake_get(api)),
            mock.patch.object(sys, "argv", argv),
            mock.patch.dict(os.environ, {"GH_TOKEN": "t"}),
            contextlib.redirect_stdout(out),
        ):
            return ws.main(), out.getvalue()


class Compare(unittest.TestCase):
    def test_settings_as_expected_match(self):
        status, out = run(API)
        self.assertEqual(status, 0, out)
        self.assertIn("**All match.**", out)

    def test_a_bypass_list_the_token_cannot_see_is_listed_not_checked(self):
        status, out = run(API)
        self.assertEqual(status, 0)
        self.assertIn("- `rulesets/Protect main/bypass_actors`", out)

    def test_a_bypass_list_the_token_sees_is_checked(self):
        api = copy.deepcopy(API)
        api[f"/repos/{REPO}/rulesets/7"]["bypass_actors"] = [{"actor_type": "RepositoryRole", "actor_id": 5}]
        status, out = run(api)
        self.assertEqual(status, 1)
        self.assertIn("| `rulesets/Protect main/bypass_actors` | `[]` |", out)

    def test_a_changed_setting_differs(self):
        api = copy.deepcopy(API)
        api[f"/repos/{REPO}"]["allow_merge_commit"] = True
        status, out = run(api)
        self.assertEqual(status, 1)
        self.assertIn("| `repository/allow_merge_commit` | `false` | `true` |", out)

    def test_a_removed_required_check_differs(self):
        api = copy.deepcopy(API)
        rules = api[f"/repos/{REPO}/rulesets/7"]["rules"]
        rules[2]["parameters"]["required_status_checks"].pop()
        status, out = run(api)
        self.assertEqual(status, 1)
        self.assertIn("required_status_checks/required_status_checks", out)

    def test_the_order_of_rules_and_checks_does_not_count(self):
        api = copy.deepcopy(API)
        api[f"/repos/{REPO}/rulesets/7"]["rules"].reverse()
        self.assertEqual(run(api)[0], 0)

    def test_a_new_ruleset_differs(self):
        api = copy.deepcopy(API)
        api[f"/repos/{REPO}/rulesets?includes_parents=true"].append({"id": 8})
        api[f"/repos/{REPO}/rulesets/8"] = dict(api[f"/repos/{REPO}/rulesets/7"], name="Other")
        status, out = run(api)
        self.assertEqual(status, 1)
        self.assertIn("| `rulesets/Other/enforcement` | `(absent)` | `\"active\"` |", out)

    def test_a_disabled_ruleset_differs(self):
        api = copy.deepcopy(API)
        api[f"/repos/{REPO}/rulesets/7"]["enforcement"] = "evaluate"
        self.assertEqual(run(api)[0], 1)

    def test_a_new_collaborator_differs(self):
        api = copy.deepcopy(API)
        api[f"/repos/{REPO}/collaborators?affiliation=all&per_page=100"].append({"login": "x", "role_name": "admin"})
        status, out = run(api)
        self.assertEqual(status, 1)
        self.assertIn("| `collaborators/x` | `(absent)` | `\"admin\"` |", out)

    def test_a_hidden_setting_not_allowed_to_be_hidden_differs(self):
        api = copy.deepcopy(API)
        del api[f"/repos/{REPO}/private-vulnerability-reporting"]
        status, out = run(api)
        self.assertEqual(status, 1)
        self.assertIn("private_vulnerability_reporting", out)

    def test_settings_that_cannot_be_read_are_an_error(self):
        api = copy.deepcopy(API)
        del api[f"/repos/{REPO}"]
        status, out = run(api)
        self.assertEqual(status, 2)
        self.assertIn("couldn't read the settings", out)

    def test_a_broken_file_is_an_error(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "expected.json"
            path.write_text("{")
            out = io.StringIO()
            argv = ["watch_settings.py", "--repo", REPO, "--expected", str(path)]
            with (
                mock.patch.object(ws, "get", fake_get(API)),
                mock.patch.object(sys, "argv", argv),
                mock.patch.dict(os.environ, {"GH_TOKEN": "t"}),
                contextlib.redirect_stdout(out),
            ):
                self.assertEqual(ws.main(), 2)

    def test_the_file_is_read_from_the_commit_the_workflow_runs_on(self):
        api = copy.deepcopy(API)
        content = base64.b64encode(json.dumps(EXPECTED).encode()).decode()
        api[f"/repos/{REPO}/contents/.github/settings-expected.json?ref=abc"] = {"content": content}
        out = io.StringIO()
        argv = ["watch_settings.py", "--repo", REPO, "--from-api"]
        with (
            mock.patch.object(ws, "get", fake_get(api)),
            mock.patch.object(sys, "argv", argv),
            mock.patch.dict(os.environ, {"GH_TOKEN": "t", "GITHUB_SHA": "abc"}),
            contextlib.redirect_stdout(out),
        ):
            self.assertEqual(ws.main(), 0, out.getvalue())

    def test_the_report_is_written_to_a_file_too(self):
        with tempfile.TemporaryDirectory() as d:
            report = Path(d) / "report.md"
            status, out = run(API, EXPECTED, "--report", str(report))
            self.assertEqual(report.read_text(), out)

    def test_a_snapshot_is_in_the_files_form(self):
        status, out = run(API, EXPECTED, "--snapshot")
        self.assertEqual(status, 0)
        now = json.loads(out)
        now["rulesets"]["Protect main"]["bypass_actors"] = []
        self.assertEqual(dict(now, may_be_hidden=EXPECTED["may_be_hidden"]), EXPECTED)


if __name__ == "__main__":
    unittest.main()
