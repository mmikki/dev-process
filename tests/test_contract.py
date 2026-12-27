"""The contract delta: made-up Python sources before and after, and the
flags and the card it gives in the pack."""

import base64
import sys
import tomllib
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "evidence"))
import contract  # noqa: E402
import pack  # noqa: E402

ADAPTER = """
[areas.core]
paths = ["src/**"]

[areas.docs]
paths = ["*.md"]
markers = ["docs"]

[contract]
changelog = "CHANGELOG.md"

[contract.python]
paths = ["src/pkg/**.py"]
exports = "src/pkg/__init__.py"
public = ["src/pkg/wire.py"]
records = { append = 1, append_after = 2 }
schema = "src/pkg/journal.py:_MIGRATIONS"
"""
CONFIG = pack.Config(tomllib.loads(ADAPTER))
PY = CONFIG.python

INIT = 'from .core import Server, start\n\n__all__ = ["Server", "start"]\n'

CORE = '''
class Server:
    def __init__(self, journal, port=0):
        pass

    def send(self, data, *, timeout=5):
        pass

    @property
    def address(self):
        pass

    def _private(self):
        pass


def start(journal):
    journal.append("lifecycle", "server.started")


def helper(x):
    pass
'''


def run(before, after, init=(INIT, INIT), heads=None):
    sources = {"src/pkg/__init__.py": init}
    sources.update(after_or(before, after))
    return contract.delta(sources, PY, heads)


def after_or(before, after):
    paths = set(before) | set(after)
    return {p: (before.get(p), after.get(p)) for p in paths}


def changes(result):
    items, _ = result
    return [(i["key"], i["change"], i["breaks"]) for i in items]


class Signatures(unittest.TestCase):
    def sig(self, text):
        return contract.signature(contract.ast.parse(f"def f{text}: pass").body[0].args)

    def check(self, old, new):
        return contract.compare_signatures(self.sig(old), self.sig(new))

    def test_a_parameter_added_with_a_default_does_not_break(self):
        self.assertEqual(self.check("(a)", "(a, b=1)"), (False, ["`b` added"]))

    def test_a_required_parameter_added_breaks(self):
        self.assertTrue(self.check("(a)", "(a, b)")[0])
        self.assertTrue(self.check("(a)", "(a, *, b)")[0])

    def test_a_parameter_removed_or_made_required_breaks(self):
        self.assertTrue(self.check("(a, b=1)", "(a)")[0])
        self.assertEqual(self.check("(a, b=1)", "(a, b)"), (True, ["`b` made required"]))

    def test_positional_parameters_reordered_break(self):
        breaks, reasons = self.check("(a, b)", "(b, a)")
        self.assertTrue(breaks)
        self.assertIn("`a` moved from position 1 to 2", reasons)

    def test_made_keyword_only_breaks_and_the_reverse_does_not(self):
        self.assertTrue(self.check("(a, b=1)", "(a, *, b=1)")[0])
        self.assertFalse(self.check("(a, *, b=1)", "(a, b=1)")[0])

    def test_a_default_changed_is_a_change_not_a_break(self):
        self.assertEqual(self.check("(a=1)", "(a=2)"), (False, ["`a` default 1 → 2"]))

    def test_star_args_added_do_not_break_and_removed_do(self):
        self.assertFalse(self.check("(a)", "(a, **kw)")[0])
        self.assertTrue(self.check("(a, *rest)", "(a)")[0])


class Delta(unittest.TestCase):
    def test_nothing_changed_gives_nothing(self):
        self.assertEqual(run({"src/pkg/core.py": CORE}, {"src/pkg/core.py": CORE}), ([], []))

    def test_a_method_added_is_an_addition(self):
        after = CORE.replace("    def _private", "    def reload(self, acl=None):\n        pass\n\n    def _private")
        self.assertEqual(changes(run({"src/pkg/core.py": CORE}, {"src/pkg/core.py": after})), [
            ("pkg.Server.reload", "added", False),
        ])

    def test_private_and_unexported_names_are_not_the_api(self):
        after = CORE.replace("def helper(x)", "def helper(y, z)").replace("_private(self)", "_private(self, n)")
        self.assertEqual(changes(run({"src/pkg/core.py": CORE}, {"src/pkg/core.py": after})), [])

    def test_a_signature_made_incompatible_breaks(self):
        after = CORE.replace("def send(self, data, *, timeout=5)", "def send(self, data, timeout)")
        result = run({"src/pkg/core.py": CORE}, {"src/pkg/core.py": after})
        self.assertEqual(changes(result), [("pkg.Server.send", "changed", True)])
        self.assertIn("`timeout` made required", result[0][0]["why"])

    def test_a_name_removed_from_all_breaks(self):
        init = INIT.replace(', "start"', "")
        self.assertEqual(changes(run({}, {}, init=(INIT, init))), [("pkg.start", "removed", True)])

    def test_a_name_added_to_all_is_one_addition(self):
        init = INIT.replace("Server, start", "Server, start, stop").replace('"start"]', '"start", "stop"]')
        after = CORE + "\n\ndef stop(journal, code):\n    pass\n"
        self.assertEqual(changes(run({"src/pkg/core.py": CORE}, {"src/pkg/core.py": after}, init=(INIT, init))), [
            ("pkg.stop", "added", False),
        ])

    def test_a_class_removed_stands_for_its_members(self):
        init = INIT.replace("Server, ", "").replace('"Server", ', "")
        after = CORE[CORE.index("def start") :]
        self.assertEqual(changes(run({"src/pkg/core.py": CORE}, {"src/pkg/core.py": after}, init=(INIT, init))), [
            ("pkg.Server", "removed", True),
        ])

    def test_an_exported_class_moved_between_modules_is_unchanged(self):
        init = INIT.replace("from .core import Server, start", "from .core import start\nfrom .server import Server")
        server = CORE[: CORE.index("def start")]
        core = CORE[CORE.index("def start") :]
        before = {"src/pkg/core.py": CORE}
        after = {"src/pkg/core.py": core, "src/pkg/server.py": server}
        self.assertEqual(changes(run(before, after, init=(INIT, init))), [])

    def test_every_public_name_of_a_public_module_counts(self):
        before = {"src/pkg/wire.py": "def encode(x):\n    pass\n\nMAX = 4\n"}
        after = {"src/pkg/wire.py": "def encode(x, y):\n    pass\n"}
        self.assertEqual(changes(run(before, after)), [
            ("pkg.wire.MAX", "removed", True),
            ("pkg.wire.encode", "changed", True),
        ])

    def test_a_dataclass_field_without_a_default_added_breaks(self):
        before = {"src/pkg/wire.py": "@dataclass\nclass Record:\n    seq: int\n"}
        added = {"src/pkg/wire.py": "@dataclass\nclass Record:\n    seq: int\n    channel: str\n"}
        optional = {"src/pkg/wire.py": "@dataclass\nclass Record:\n    seq: int\n    channel: str = ''\n"}
        self.assertEqual(changes(run(before, added)), [("pkg.wire.Record.channel", "added", True)])
        self.assertEqual(changes(run(before, optional)), [("pkg.wire.Record.channel", "added", False)])

    def test_a_record_type_added_is_an_addition(self):
        after = CORE.replace('"server.started")', '"server.started")\n    journal.append("lifecycle", "server.ready")')
        self.assertEqual(changes(run({"src/pkg/core.py": CORE}, {"src/pkg/core.py": after})), [
            ("record server.ready", "added", False),
        ])

    def test_append_after_takes_the_type_from_its_third_argument(self):
        line = '    journal.append_after(f, "lifecycle", "server.sent")\n'
        after = CORE.replace('"server.started")\n', '"server.started")\n' + line)
        self.assertEqual(changes(run({"src/pkg/core.py": CORE}, {"src/pkg/core.py": after})), [
            ("record server.sent", "added", False),
        ])

    def test_a_record_type_gone_from_one_file_but_emitted_elsewhere_is_not_removed(self):
        after = CORE.replace('journal.append("lifecycle", "server.started")', "pass")
        before, now = {"src/pkg/core.py": CORE}, {"src/pkg/core.py": after}
        self.assertEqual(changes(run(before, now)), [("record server.started", "removed", True)])
        elsewhere = {"src/pkg/core.py": after, "src/pkg/boot.py": 'j.append("lifecycle", "server.started")'}
        self.assertEqual(changes(run(before, now, heads=lambda: elsewhere)), [])
        self.assertEqual(changes(run(before, now, heads=lambda: {"src/pkg/core.py": after})), [
            ("record server.started", "removed", True),
        ])

    def test_options_fixtures_and_arguments(self):
        before = {"src/pkg/plugin.py": (
            "def pytest_addoption(parser):\n    parser.addoption('--pkg-dut', default=None)\n\n"
            "@pytest.fixture\ndef journal():\n    pass\n\n"
            "def main():\n    p.add_argument('db', nargs='?')\n"
        )}
        after = {"src/pkg/plugin.py": (
            "def pytest_addoption(parser):\n    parser.addoption('--pkg-board', default=None)\n\n"
            "@pytest.fixture(name='run_journal')\ndef journal():\n    pass\n\n"
            "def main():\n    p.add_argument('db', nargs='?')\n    p.add_argument('test')\n"
        )}
        self.assertEqual(changes(run(before, after)), [
            ("argument pkg.plugin test", "added", True),
            ("fixture journal", "removed", True),
            ("fixture run_journal", "added", False),
            ("option --pkg-board", "added", False),
            ("option --pkg-dut", "removed", True),
        ])

    def test_a_new_commands_required_argument_does_not_break(self):
        # tiny-test-harness #62: nobody calls a command that is new.
        command = "def main():\n    p.add_argument('contract')\n    p.add_argument('--strict', required=True)\n"
        self.assertEqual(changes(run({}, {"src/pkg/check.py": command})), [
            ("argument pkg.check --strict", "added", False),
            ("argument pkg.check contract", "added", False),
        ])

    def test_a_required_argument_in_a_file_that_was_there_breaks(self):
        command = "def main():\n    p.add_argument('contract')\n"
        before = {"src/pkg/check.py": "def main():\n    pass\n"}
        self.assertEqual(changes(run(before, {"src/pkg/check.py": command})), [
            ("argument pkg.check contract", "added", True),
        ])

    def test_a_command_moved_into_a_package_is_not_new(self):
        before = {"src/pkg/check.py": "p.add_argument('contract')\n"}
        after = {"src/pkg/check/__init__.py": "p.add_argument('contract')\np.add_argument('log')\n"}
        self.assertEqual(changes(run(before, after)), [("argument pkg.check log", "added", True)])

    def test_the_schema_version_raised_is_a_change_not_a_break(self):
        before = {"src/pkg/journal.py": "_MIGRATIONS = {1: 'a', 2: 'b'}\n"}
        after = {"src/pkg/journal.py": "_MIGRATIONS = {1: 'a', 2: 'b', 3: 'c'}\n"}
        result = run(before, after)
        self.assertEqual(changes(result), [("journal schema version", "changed", False)])
        self.assertEqual(result[0][0]["why"], "2 → 3")
        self.assertTrue(changes(run(after, before))[0][2])

    def test_a_file_that_does_not_parse_is_not_read_not_passed(self):
        items, unread = run({"src/pkg/core.py": CORE}, {"src/pkg/core.py": "def broken(:\n"})
        self.assertEqual(unread, ["src/pkg/core.py"])

    def test_a_new_file_and_a_removed_one(self):
        self.assertEqual(changes(run({}, {"src/pkg/wire.py": "def encode(x):\n    pass\n"})), [
            ("pkg.wire.encode", "added", False),
        ])
        self.assertEqual(changes(run({"src/pkg/wire.py": "def encode(x):\n    pass\n"}, {})), [
            ("pkg.wire.encode", "removed", True),
        ])


class ModuleLists(unittest.TestCase):
    """`__all__` in a module of `public`."""

    WIRE = "def encode(x):\n    pass\n\n\ndef table(x):\n    pass\n"

    def wire(self, before, after, heads=None):
        return changes(run({"src/pkg/wire.py": before}, {"src/pkg/wire.py": after}, heads=heads))

    def test_a_name_left_out_of_it_is_not_the_api(self):
        before = '__all__ = ["encode"]\n' + self.WIRE
        self.assertEqual(self.wire(before, before.replace("table(x)", "table(y, z)")), [])
        self.assertEqual(len(self.wire(self.WIRE, self.WIRE.replace("table(x)", "table(y, z)"))), 1)

    def test_a_list_that_leaves_a_name_out_removes_it(self):
        listed = '__all__ = ["encode"]\n'
        for after, why in ((self.WIRE, "left out of `__all__`, still defined"), ("def encode(x):\n    pass\n", "")):
            items, _ = run({"src/pkg/wire.py": self.WIRE}, {"src/pkg/wire.py": listed + after})
            self.assertEqual(items, [{"key": "pkg.wire.table", "change": "removed", "breaks": True, "why": why}])

    def test_a_name_added_to_it_is_an_addition(self):
        before = '__all__ = ["encode"]\n' + self.WIRE
        self.assertEqual(self.wire(before, before.replace('"encode"', '"encode", "table"')), [
            ("pkg.wire.table", "added", False),
        ])  # fmt: skip

    def test_a_list_that_is_not_written_out_hides_nothing(self):
        for written in (
            '__all__ = ["encode"] + more\n',
            '__all__ = ["encode"]\n__all__ += more\n',
            '__all__ = [NAME]\n',
            "__all__ = names()\n",
        ):
            with self.subTest(written):
                changed = self.wire(written + self.WIRE, written + self.WIRE.replace("table(x)", "table(y, z)"))
                self.assertEqual(changed, [("pkg.wire.table", "changed", True)])

    def test_it_may_be_annotated_or_a_tuple(self):
        for written in ('__all__: list[str] = ["encode"]\n', '__all__ = ("encode",)\n'):
            with self.subTest(written):
                self.assertEqual(self.wire(written + self.WIRE, written + "def encode(x):\n    pass\n"), [])

    def test_a_name_it_imports_is_its_own_too(self):
        before = 'from .logs import Event\n\n__all__ = ["Event"]\n'
        self.assertEqual(self.wire(before, "__all__ = []\n"), [("pkg.wire.Event", "removed", True)])

    def test_a_class_moved_to_another_module_is_compared_there(self):
        event = "class Event:\n    def get(self, key):\n        pass\n"
        before = '__all__ = ["Event"]\n' + event
        after = 'from .logs import Event\n\n__all__ = ["Event"]\n'
        self.assertEqual(self.wire(before, after, lambda: {"src/pkg/logs.py": event}), [])
        changed = event.replace("get(self, key)", "get(self, key, default)")
        self.assertEqual(self.wire(before, after, lambda: {"src/pkg/logs.py": changed}), [
            ("pkg.wire.Event.get", "changed", True),
        ])  # fmt: skip
        self.assertEqual(self.wire(before, after), [])  # not found: the name is still there
        self.assertEqual(self.wire(after, before), [])  # moved in


class Attributes(unittest.TestCase):
    """What a class's methods set on `self`."""

    def attributes(self, body):
        cls = contract.ast.parse("class Server:\n" + body).body[0]
        return {name for name, (kind, _) in contract.members(cls).items() if kind == "attribute"}

    def test_one_renamed_in_the_constructor_breaks(self):
        before = "class Server:\n    def __init__(self):\n        self.port = 1\n        self.peers = []\n"
        after = before.replace("self.peers", "self._peers")
        self.assertEqual(changes(run({"src/pkg/wire.py": before}, {"src/pkg/wire.py": after})), [
            ("pkg.wire.Server.peers", "removed", True),
        ])  # fmt: skip

    def test_every_way_to_set_one_counts_in_any_method(self):
        self.assertEqual(self.attributes(
            "    def __init__(me, port):\n"
            "        me.host, (me.port, *me.rest) = port\n"
            "        me.name: str = ''\n"
            "        me._own = me.other.inner = 1\n"
            "        if port:\n"
            "            with open(port) as me.file:\n"
            "                pass\n"
            "    def start(self):\n"
            "        self.count += 1\n"
            "        print(self.read_only)\n"
            "        def later():\n"
            "            self.late = 1\n"
        ), {"host", "port", "rest", "name", "file", "count", "late"})  # fmt: skip

    def test_another_objects_attributes_do_not_count(self):
        self.assertEqual(self.attributes(
            "    def __init__(self):\n"
            "        class Handler:\n"
            "            def do(self):\n"
            "                self.path = 1\n"
            "        def patch(self):\n"
            "            self.patched = 1\n"
            "    @staticmethod\n"
            "    def make(thing):\n"
            "        thing.made = 1\n"
            "    @classmethod\n"
            "    def load(cls):\n"
            "        cls.loaded = 1\n"
            "    def none():\n"
            "        pass\n"
        ), set())  # fmt: skip

    def test_a_property_or_field_that_a_method_sets_stays_one(self):
        cls = contract.ast.parse(
            "@dataclass\nclass Dut:\n    id: str\n    def __post_init__(self):\n        self.id = 'x'\n"
        ).body[0]
        self.assertEqual(contract.members(cls), {"id": ("field", False)})

    def test_one_that_a_base_class_sets_now_is_not_removed(self):
        before = "class Server(Channel):\n    def __init__(self):\n        self.name = 1\n"
        after = "class Server(Channel):\n    def __init__(self):\n        pass\n"
        base = "class Channel:\n    def __init__(self):\n        self.name = 1\n"
        self.assertEqual(changes(run(
            {"src/pkg/wire.py": before}, {"src/pkg/wire.py": after}, heads=lambda: {"src/pkg/channel.py": base}
        )), [])  # fmt: skip


class AtTheHead(unittest.TestCase):
    """What the files a change didn't touch say, read at the head."""

    LOGS = "class LogChannel:\n    def wait_for_line(self, text):\n        pass\n"
    BEFORE = "class Server:\n    def wait_for_line(self, text):\n        pass\n"

    def run_moved(self, after, heads):
        return changes(run({"src/pkg/core.py": self.BEFORE}, {"src/pkg/core.py": after}, heads=lambda: heads))

    def test_a_method_moved_to_a_base_class_is_not_removed(self):
        after = "from .logs import LogChannel\n\nclass Server(LogChannel):\n    pass\n"
        self.assertEqual(self.run_moved(after, {"src/pkg/core.py": after, "src/pkg/logs.py": self.LOGS}), [])

    def test_a_method_gone_from_the_class_and_its_bases_is_removed(self):
        after = "class Server(LogChannel):\n    pass\n"
        logs = "class LogChannel:\n    pass\n"
        self.assertEqual(self.run_moved(after, {"src/pkg/core.py": after, "src/pkg/logs.py": logs}), [
            ("pkg.Server.wait_for_line", "removed", True),
        ])

    def test_a_base_that_cannot_be_read_makes_it_not_breaking(self):
        after = "class Server(threading.Thread):\n    pass\n"
        result = run({"src/pkg/core.py": self.BEFORE}, {"src/pkg/core.py": after}, heads=lambda: {})
        self.assertEqual(changes(result), [("pkg.Server.wait_for_line", "removed", False)])
        self.assertEqual(result[0][0]["why"], "may be inherited from `threading.Thread`")

    def test_a_name_re_exported_from_another_module_is_compared_there(self):
        before = {"src/pkg/core.py": CORE}
        moved = CORE[: CORE.index("def start")]
        core = "from .boot import start\n" + moved
        boot = CORE[CORE.index("def start") :].replace("def start(journal)", "def start(journal, port)")
        heads = {"src/pkg/core.py": core, "src/pkg/boot.py": boot}
        self.assertEqual(changes(run(before, {"src/pkg/core.py": core}, heads=lambda: heads)), [
            ("pkg.start", "changed", True),
        ])

    def test_without_the_head_a_moved_method_counts_as_removed(self):
        after = "class Server(LogChannel):\n    pass\n"
        self.assertEqual(changes(run({"src/pkg/core.py": self.BEFORE}, {"src/pkg/core.py": after})), [
            ("pkg.Server.wait_for_line", "removed", True),
        ])


class BreakingEntry(unittest.TestCase):
    def test_a_breaking_heading_with_text_under_unreleased(self):
        text = "# Changelog\n\n## [Unreleased]\n\n### Breaking\n\n- `send` takes a timeout.\n\n## [0.1.0]\n"
        self.assertTrue(contract.breaking_entry(text))

    def test_an_empty_heading_or_one_in_a_release_does_not_count(self):
        self.assertFalse(contract.breaking_entry("## [Unreleased]\n\n### Breaking\n\n### Added\n\n- x\n"))
        self.assertFalse(contract.breaking_entry("## [Unreleased]\n\n## [0.1.0]\n\n### Breaking\n\n- x\n"))
        self.assertFalse(contract.breaking_entry(None))


# In the pack

BODY = "Intent: a plan\nAreas: core\n\n## Explanation\n\n{}\n\nBlind spots: none\n"


def packed(items, entry=False, unread=(), explained=""):
    pr = {"number": 5, "head_sha": "abcdef0123456789", "author": "mmikki-agent", "body": BODY.format(explained)}
    files = [{"filename": "src/pkg/core.py", "additions": 1, "deletions": 1}]
    checks = [{"name": "check", "state": "success"}]
    c = {"items": items, "unread": list(unread), "breaking_entry": entry}
    return pack.compute(pr, files, [], checks, CONFIG, contract=c)


ADDED = {"key": "pkg.Server.reload", "change": "added", "breaks": False, "why": ""}
BROKEN = {"key": "pkg.Server.send", "change": "changed", "breaks": True, "why": "`timeout` made required"}


def ids(r):
    return [f["id"] for f in r["flags"]]


class InThePack(unittest.TestCase):
    def test_no_change_is_green(self):
        r = packed([])
        self.assertEqual(ids(r), [])
        self.assertIn("🟢 contract unchanged", pack.render(r))
        self.assertIn("The public API didn't change.", pack.render(r))

    def test_an_addition_is_amber_c1_and_needs_the_explanation(self):
        r = packed([ADDED])
        self.assertEqual(ids(r), ["C1", "E1"])
        r = packed([ADDED], explained="- C1: `reload`, planned.")
        self.assertEqual(ids(r), ["C1"])
        self.assertTrue(r["passes"])
        self.assertIn("🟡 contract 1 added", pack.render(r))

    def test_a_break_with_a_breaking_entry_is_red_c2(self):
        r = packed([BROKEN], entry=True, explained="- C2: listed.")
        self.assertEqual(ids(r), ["C2"])
        self.assertTrue(r["passes"])
        text = pack.render(r)
        self.assertIn("🔴 contract 1 changed, 1 breaking", text)
        self.assertIn("`pkg.Server.send` changed: `timeout` made required", text)
        self.assertIn("has Breaking entry", text)

    def test_a_break_without_an_entry_fails_whatever_the_explanation(self):
        r = packed([BROKEN], explained="- C3: it's fine, really.")
        self.assertEqual(ids(r), ["C3"])
        self.assertFalse(r["passes"])
        self.assertEqual(r["fails_on"], ["C3"])
        self.assertIn("has **no** Breaking entry", pack.render(r))

    def test_a_file_not_read_is_amber_c4(self):
        r = packed([], unread=["src/pkg/core.py"], explained="- C4: generated.")
        self.assertEqual(ids(r), ["C4"])
        self.assertIn("🟡 contract unchanged", pack.render(r))

    def test_no_contract_file_changed_is_green_and_without_rules_none(self):
        pr = {"number": 5, "head_sha": "abcdef0", "author": "a", "body": BODY.format("")}
        r = pack.compute(pr, [{"filename": "README.md"}], [], [], CONFIG)
        self.assertEqual(r["contract"]["light"], "green")
        r = pack.compute(pr, [{"filename": "README.md"}], [], [], pack.Config({}))
        self.assertIn("⚪ contract ·", pack.render(r))


def b64(text):
    return {"encoding": "base64", "content": base64.b64encode(text.encode()).decode()}


class Reading(unittest.TestCase):
    """read_contract() against a fake API: what it fetches, at which commit."""

    def answers(self):
        repo = "o/p"
        return {
            f"/repos/{repo}/compare/base...head": {"merge_base_commit": {"sha": "mb"}},
            f"/repos/{repo}/contents/src/pkg/__init__.py?ref=mb": b64(INIT),
            f"/repos/{repo}/contents/src/pkg/__init__.py?ref=head": b64(INIT),
            f"/repos/{repo}/contents/src/pkg/core.py?ref=mb": b64(CORE),
            f"/repos/{repo}/contents/src/pkg/core.py?ref=head": b64(CORE.replace("port=0", "port")),
            f"/repos/{repo}/contents/CHANGELOG.md?ref=head": b64("## [Unreleased]\n"),
        }

    def read(self, answers, files):
        def get(path, token):
            if path not in answers:
                raise pack.ApiError(f"GET {path}: 404", 404)
            return answers[path]

        info = {"base_sha": "base", "head_sha": "head"}
        with mock.patch.object(pack, "get", get):
            return pack.read_contract("o/p", info, files, CONFIG, "t")

    def test_the_sources_are_read_at_the_merge_base_and_the_head(self):
        c = self.read(self.answers(), [{"filename": "src/pkg/core.py", "status": "modified"}])
        self.assertEqual([(i["key"], i["breaks"]) for i in c["items"]], [("pkg.Server.__init__", True)])
        self.assertFalse(c["breaking_entry"])

    def test_nothing_is_read_when_no_contract_file_changed(self):
        self.assertIsNone(self.read({}, [{"filename": "README.md", "status": "modified"}]))

    def test_a_file_too_large_for_the_api_is_not_read(self):
        answers = self.answers()
        answers["/repos/o/p/contents/src/pkg/core.py?ref=head"] = {"encoding": "none", "content": ""}
        c = self.read(answers, [{"filename": "src/pkg/core.py", "status": "modified"}])
        self.assertEqual(c["unread"], ["src/pkg/core.py"])

    def test_a_server_error_is_an_error_not_a_pass(self):
        answers = self.answers()

        def get(path, token):
            if "core.py" in path:
                raise pack.ApiError(f"GET {path}: 500", 500)
            return answers[path]

        with mock.patch.object(pack, "get", get), self.assertRaises(pack.ApiError):
            pack.read_contract("o/p", {"base_sha": "base", "head_sha": "head"},
                               [{"filename": "src/pkg/core.py", "status": "modified"}], CONFIG, "t")


if __name__ == "__main__":
    unittest.main()
