"""The contract delta (docs/release-process.md, section 15.2): a Python
project's public API, read from its source before and after a change with
the standard library's ast module, which parses the text and runs none of
it, and compared item by item.

The public API, as the adapter's [contract.python] defines it:
- the names in `__all__` of the modules in `public`, or every public name
  (not starting with _) of one that has none;
- the names in `__all__` of the `exports` file, wherever they are defined;
- for each function and method its signature, for each class its public
  methods, properties and fields, and the attributes that its methods set;
- the record types its code emits: the string argument of the calls named
  in `records`, at the index given there, or `type=`;
- the pytest plugin's options (`addoption`) and fixtures (`@pytest.fixture`),
  and the command line's arguments (`add_argument`);
- the schema's version: `schema = "path:NAME"`, NAME an integer or a dict
  whose largest integer key is the version.
"""

import ast
import builtins
import re

# A record type, a fixture or a plugin option can move between files: one
# gone from a changed file is looked for in the others before it counts.
GLOBAL = ("record ", "fixture ", "option ")

# The kind of a name in a public module's `__all__` that it imports.
ELSEWHERE = "defined elsewhere"


class PythonContract:
    def __init__(self, data, glob_regex):
        self.paths = [glob_regex(p) for p in data["paths"]]
        self.public = [glob_regex(p) for p in data.get("public", [])]
        self.exports = data.get("exports")
        self.records = data.get("records", {})
        self.schema_path, _, self.schema_name = data.get("schema", "").partition(":")
        root = (self.exports or "").rsplit("/", 1)[0]
        self.root = root
        self.package = root.rsplit("/", 1)[-1]

    def watches(self, path):
        return any(p.match(path) for p in self.paths) or path == self.exports

    def extra_paths(self):
        """Read whenever the part is: the exports file."""
        return [self.exports] if self.exports else []

    def delta(self, sources, heads=None):
        return delta(sources, self, heads)

    def module_of(self, path):
        """The dotted module of a path under the package's directory."""
        rel = path[len(self.root) + 1 :] if self.root and path.startswith(self.root + "/") else path
        rel = rel[: -len(".py")] if rel.endswith(".py") else rel
        rel = rel[: -len("/__init__")] if rel.endswith("/__init__") else rel
        return ".".join([self.package, *rel.split("/")]) if rel != "__init__" else self.package


# Reading one file


def signature(args):
    """The parameters: name, kind, and the default as text (None: none)."""
    out = []
    positional = [*args.posonlyargs, *args.args]
    defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
    for i, a in enumerate(positional):
        kind = "positional-only" if i < len(args.posonlyargs) else "positional"
        d = defaults[i]
        out.append({"name": a.arg, "kind": kind, "default": None if d is None else ast.unparse(d)})
    if args.vararg:
        out.append({"name": args.vararg.arg, "kind": "*", "default": None})
    for a, d in zip(args.kwonlyargs, args.kw_defaults, strict=True):
        out.append({"name": a.arg, "kind": "keyword", "default": None if d is None else ast.unparse(d)})
    if args.kwarg:
        out.append({"name": args.kwarg.arg, "kind": "**", "default": None})
    return out


def decorator_names(node):
    names = []
    for d in node.decorator_list:
        d = d.func if isinstance(d, ast.Call) else d
        names.append(ast.unparse(d))
    return names


def public(name):
    return not name.startswith("_")


def attributes_set(method):
    """The public attributes that a method sets on its instance, `self.x =`,
    whatever its first parameter is called. A class defined in the method,
    and a function there that takes that name anew, have instances of their
    own."""
    args = [*method.args.posonlyargs, *method.args.args]
    if not args or {n.split(".")[-1] for n in decorator_names(method)} & {"staticmethod", "classmethod"}:
        return []
    instance = args[0].arg
    found, todo = [], list(method.body)
    while todo:
        node = todo.pop(0)
        if isinstance(node, ast.ClassDef):
            continue
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            if instance in {n.arg for n in ast.walk(node.args) if isinstance(n, ast.arg)}:
                continue
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.ctx, ast.Store)
            and isinstance(node.value, ast.Name)
            and node.value.id == instance
            and public(node.attr)
        ):
            found.append(node.attr)
        todo += ast.iter_child_nodes(node)
    return found


def members(cls):
    """A class's public items: methods (with __init__), properties, fields,
    and the attributes that any of its methods sets."""
    items = {}
    dataclass = any(n.split(".")[-1] == "dataclass" for n in decorator_names(cls))
    for node in cls.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if not (public(node.name) or node.name == "__init__"):
                continue
            if any(n.split(".")[-1] in ("property", "cached_property") for n in decorator_names(node)):
                items[node.name] = ("property", None)
            else:
                items[node.name] = ("method", signature(node.args))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and public(node.target.id):
            kind = "field" if dataclass else "attribute"
            items[node.target.id] = (kind, node.value is not None)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and public(t.id):
                    items[t.id] = ("attribute", True)
    for node in cls.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for name in attributes_set(node):
                items.setdefault(name, ("attribute", True))
    return items


def definitions(tree):
    """A module's top-level public names: functions, classes, constants."""
    out = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and public(node.name):
            out[node.name] = ("function", signature(node.args), None)
        elif isinstance(node, ast.ClassDef) and public(node.name):
            out[node.name] = ("class", [ast.unparse(b) for b in node.bases], members(node))
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t, ast.Name) and public(t.id) and t.id != "__all__":
                    out[t.id] = ("constant", None, None)
    return out


def string(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def calls(tree, contract, module):
    """Record types, plugin options and fixtures, and command-line
    arguments: (key, breaks when added)."""
    out = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for d in node.decorator_list:
                call = d if isinstance(d, ast.Call) else None
                name = ast.unparse(call.func if call else d)
                if name.split(".")[-1] == "fixture":
                    alias = next((string(k.value) for k in (call.keywords if call else []) if k.arg == "name"), None)
                    out[f"fixture {alias or node.name}"] = False
        if not isinstance(node, ast.Call):
            continue
        func = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
        if func in contract.records:
            i = contract.records[func]
            kind = string(node.args[i]) if len(node.args) > i else None
            kind = kind or next((string(k.value) for k in node.keywords if k.arg == "type"), None)
            if kind:
                out[f"record {kind}"] = False
        elif func in ("addoption", "add_argument"):
            names = [s for s in (string(a) for a in node.args) if s]
            if not names:
                continue
            kw = {k.arg: k.value for k in node.keywords}
            required = isinstance(kw.get("required"), ast.Constant) and kw["required"].value is True
            if not names[0].startswith("-"):
                nargs = string(kw["nargs"]) if "nargs" in kw else None
                required = nargs not in ("?", "*") and "default" not in kw
            label = max(names, key=len)
            key = f"option {label}" if func == "addoption" else f"argument {module} {label}"
            out[key] = required
    return out


def listed(tree):
    """The names in a module's `__all__`, or None: it has none, or one that
    isn't written out as a plain list, so every public name counts."""
    names = None
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else [getattr(node, "target", None)]
        if not any(isinstance(t, ast.Name) and t.id == "__all__" for t in targets):
            continue
        value = getattr(node, "value", None)
        if isinstance(node, ast.AugAssign) or not isinstance(value, (ast.List, ast.Tuple)):
            return None
        if not all(string(e) for e in value.elts):
            return None
        names = {string(e) for e in value.elts}
    return names


def exports(source):
    """The names in __all__, and the module each comes from."""
    tree = ast.parse(source)
    names, origin = set(), {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets):
            if isinstance(node.value, (ast.List, ast.Tuple)):
                names = {string(e) for e in node.value.elts if string(e)}
        elif isinstance(node, ast.ImportFrom) and node.level == 1:
            for alias in node.names:
                origin[alias.asname or alias.name] = node.module or ""
    return names, origin


def schema_version(source, name):
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            v = node.value
            if isinstance(v, ast.Constant) and isinstance(v.value, int):
                return v.value
            if isinstance(v, ast.Dict):
                keys = [k.value for k in v.keys if isinstance(k, ast.Constant) and isinstance(k.value, int)]
                return max(keys) if keys else None
    return None


def api(source, path, contract, exported):
    """The items of one file: key -> (kind, signature or detail)."""
    tree = ast.parse(source)
    module = contract.module_of(path)
    names, origin = exported
    here = module.rsplit(".", 1)[-1] if module != contract.package else ""
    items = {}
    whole = any(p.match(path) for p in contract.public)
    defined = definitions(tree)
    listing = listed(tree) if whole else None
    if listing is not None and path != contract.exports:
        # A name listed here and defined elsewhere is this module's too.
        for name in listing - defined.keys():
            items[f"{module}.{name}"] = (ELSEWHERE, None)
    for name, (kind, sig, inner) in defined.items():
        prefixes = []
        if whole and (listing is None or name in listing):
            prefixes.append(f"{module}.{name}")
        if name in names and origin.get(name) == here:
            prefixes.append(f"{contract.package}.{name}")
        for prefix in prefixes:
            items[prefix] = (kind, sig)
            for member, (mkind, detail) in (inner or {}).items():
                items[f"{prefix}.{member}"] = (mkind, detail)
    for key, breaks in calls(tree, contract, module).items():
        items[key] = ("call", breaks)
    return items


# Comparing


def compare_signatures(old, new):
    """(breaks, reasons): how a call written for old fares with new."""
    breaks, reasons = False, []
    by_name = {p["name"]: p for p in new}
    kinds = {p["kind"] for p in new}
    for p in old:
        q = by_name.get(p["name"])
        if p["kind"] in ("*", "**"):
            if p["kind"] not in kinds:
                breaks = True
                reasons.append(f"{p['kind']}{p['name']} removed")
            continue
        if q is None:
            breaks = True
            reasons.append(f"`{p['name']}` removed")
            continue
        if q["kind"] != p["kind"]:
            widened = (p["kind"], q["kind"]) in (("keyword", "positional"), ("positional-only", "positional"))
            breaks = breaks or not widened
            reasons.append(f"`{p['name']}` {p['kind']} → {q['kind']}")
        if p["default"] is not None and q["default"] is None:
            breaks = True
            reasons.append(f"`{p['name']}` made required")
        elif p["default"] != q["default"] and p["default"] is not None:
            reasons.append(f"`{p['name']}` default {p['default']} → {q['default']}")
    old_pos = [p["name"] for p in old if p["kind"] in ("positional-only", "positional")]
    new_pos = [p["name"] for p in new if p["kind"] in ("positional-only", "positional")]
    for i, name in enumerate(old_pos):
        if name in new_pos and new_pos.index(name) != i:
            breaks = True
            reasons.append(f"`{name}` moved from position {i + 1} to {new_pos.index(name) + 1}")
    old_names = {p["name"] for p in old}
    for q in new:
        if q["name"] in old_names:
            continue
        if q["kind"] in ("*", "**") or q["default"] is not None:
            reasons.append(f"`{q['name']}` added")
        else:
            breaks = True
            reasons.append(f"required `{q['name']}` added")
    return breaks, reasons


def compare(before, after):
    """Items added, changed and removed: key, change, breaks, why."""
    out = []
    for key in sorted(before.keys() | after.keys()):
        b, a = before.get(key), after.get(key)
        if b == a:
            continue
        if b is None:
            kind, detail = a
            breaks = (kind == "call" and detail) or (kind == "field" and not detail)
            why = "a required one" if breaks else ""
            out.append({"key": key, "change": "added", "breaks": bool(breaks), "why": why})
        elif a is None:
            out.append({"key": key, "change": "removed", "breaks": True, "why": ""})
        elif b[0] in ("function", "method") and a[0] in ("function", "method"):
            breaks, reasons = compare_signatures(b[1], a[1])
            if reasons:
                out.append({"key": key, "change": "changed", "breaks": breaks, "why": "; ".join(reasons)})
        elif b[0] == "field" and a[0] == "field":
            breaks = b[1] and not a[1]
            why = "made required" if breaks else "given a default"
            out.append({"key": key, "change": "changed", "breaks": breaks, "why": why})
        elif b[0] != a[0]:
            out.append({"key": key, "change": "changed", "breaks": True, "why": f"{b[0]} → {a[0]}"})
    # A class added or removed stands for its members.
    whole = {i["key"] for i in out if i["change"] in ("added", "removed")}
    return [i for i in out if not any(i["key"].startswith(k + ".") for k in whole)]


class HeadIndex:
    """Every watched file at the head, read when the delta needs it: to
    find a class's inherited members, a name re-exported from another
    module, and a record type, fixture or option emitted elsewhere."""

    def __init__(self, heads, contract):
        self.heads, self.contract = heads, contract
        self._defs = None
        self._calls = None

    def _read(self):
        self._defs, self._calls = {}, set()
        for path, text in self.heads().items():
            try:
                tree = ast.parse(text)
            except SyntaxError:
                continue
            for node in tree.body:
                if isinstance(node, ast.ClassDef):
                    bases = [ast.unparse(b) for b in node.bases]
                    self._defs.setdefault(node.name, ("class", bases, members(node)))
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    self._defs.setdefault(node.name, ("function", signature(node.args), None))
            self._calls |= set(calls(tree, self.contract, self.contract.module_of(path)))

    def definition(self, name):
        if self._defs is None:
            self._read()
        return self._defs.get(name)

    def emitted(self):
        if self._calls is None:
            self._read()
        return self._calls

    def inherited(self, bases, seen=None):
        """The member names a class gets from its bases, and the bases
        that couldn't be found."""
        names, unknown = set(), []
        seen = seen or set()
        for base in bases:
            simple = base.split("[", 1)[0].rsplit(".", 1)[-1]
            if simple in seen:
                continue
            seen.add(simple)
            found = self.definition(simple)
            if found and found[0] == "class":
                names |= set(found[2])
                more, missing = self.inherited(found[1], seen)
                names |= more
                unknown += missing
            elif not hasattr(builtins, simple):
                unknown.append(base)
        return names, unknown


def delta(sources, contract, heads=None):
    """sources: path -> (text before or None, text after or None), for the
    changed files the contract watches and its exports file. heads: a
    function giving every watched file's text at the head, asked only
    when a record type, fixture or option seems gone. Returns the items
    and the files that couldn't be read."""
    unread = []

    def parse_exports(i):
        text = sources.get(contract.exports, (None, None))[i]
        if text is None:
            return set(), {}
        try:
            return exports(text)
        except SyntaxError:
            if contract.exports not in unread:
                unread.append(contract.exports)
            return set(), {}

    exported = (parse_exports(0), parse_exports(1))
    both = exported[0][0] & exported[1][0]
    pkg = contract.package + "."

    def keep(key):
        # A name exported before and after is compared here; one exported
        # on one side only is __all__'s change, below.
        if not key.startswith(pkg):
            return True
        top = key[len(pkg) :].split(".", 1)[0]
        if top in exported[0][0] | exported[1][0]:
            return top in both
        return True

    before, after = {}, {}
    still_defined = set()  # what the public modules define now: a name of it that is gone was left out
    for path, texts in sources.items():
        for i, side in ((0, before), (1, after)):
            if texts[i] is None:
                continue
            try:
                items = api(texts[i], path, contract, exported[i])
            except SyntaxError:
                if path not in unread:
                    unread.append(path)
                continue
            side.update({k: v for k, v in items.items() if keep(k)})
            if side is after and any(p.match(path) for p in contract.public):
                still_defined |= {f"{contract.module_of(path)}.{name}" for name in definitions(ast.parse(texts[i]))}
    for path, (old, _) in sources.items():
        # A new file's command has no callers yet, so an argument it requires
        # breaks none, unless the module had a command in another file.
        command = f"argument {contract.module_of(path)} "
        if old is None and not any(k.startswith(command) for k in before):
            after.update({k: (kind, False) for k, (kind, _) in after.items() if k.startswith(command)})
    index = HeadIndex(heads, contract) if heads is not None else None
    if index is not None:
        # A name exported before and after, whose definition left the
        # files read (re-exported from another module): find it at the head.
        for name in sorted(both):
            key = pkg + name
            if key in before and key not in after:
                found = index.definition(name)
                if found:
                    kind, sig, inner = found
                    after[key] = (kind, sig)
                    for member, (mkind, detail) in (inner or {}).items():
                        after[f"{key}.{member}"] = (mkind, detail)
            elif key in after and key not in before:
                # Defined before in a file this change didn't touch: not new.
                for k in [k for k in after if k == key or k.startswith(key + ".")]:
                    del after[k]
    for key in [k for k in before.keys() & after.keys() if ELSEWHERE in (before[k][0], after[k][0])]:
        settle_elsewhere(key, before, after, index)
    items = [
        i | {"why": "left out of `__all__`, still defined"}
        if i["change"] == "removed" and i["key"] in still_defined
        else i
        for i in compare(before, after)
    ]
    if index is not None:
        items = inherited_members(items, after, index)
    for name in sorted(exported[0][0] - exported[1][0]):
        items.append({"key": pkg + name, "change": "removed", "breaks": True, "why": "from `__all__`"})
    for name in sorted(exported[1][0] - exported[0][0]):
        items.append({"key": pkg + name, "change": "added", "breaks": False, "why": "to `__all__`"})

    gone = [i for i in items if i["change"] == "removed" and i["key"].startswith(GLOBAL)]
    if gone and index is not None:
        everywhere = index.emitted()
        items = [i for i in items if not (i in gone and i["key"] in everywhere)]

    if contract.schema_path in sources:
        versions = []
        for text in sources[contract.schema_path]:
            try:
                versions.append(None if text is None else schema_version(text, contract.schema_name))
            except SyntaxError:
                versions.append(None)
        old, new = versions
        if old is not None and new is not None and old != new:
            items.append({
                "key": "journal schema version",
                "change": "changed",
                "breaks": new < old,
                "why": f"{old} → {new}",
            })
    return items, unread


def settle_elsewhere(key, before, after, index):
    """A name that a public module lists on both sides, but defines on one
    at most. Moved out: compare with where the head defines it, if that can
    be found. Moved in, or in neither: nothing to compare it with, and the
    name is still there."""
    if before[key][0] != ELSEWHERE and index is not None:
        found = index.definition(key.rpartition(".")[2])
        if found:
            kind, sig, inner = found
            after[key] = (kind, sig)
            after.update({f"{key}.{member}": item for member, item in (inner or {}).items()})
            return
    for side in (before, after):
        for k in [k for k in side if k == key or k.startswith(key + ".")]:
            del side[k]


def inherited_members(items, after, index):
    """A member gone from a class that still has it from a base isn't
    removed; one whose base can't be read may be inherited, and isn't
    counted as breaking."""
    out = []
    for i in items:
        owner, _, member = i["key"].rpartition(".")
        cls = after.get(owner)
        if i["change"] != "removed" or not cls or cls[0] != "class" or not cls[1]:
            out.append(i)
            continue
        names, unknown = index.inherited(cls[1])
        if member in names:
            continue
        if unknown:
            i = {**i, "breaks": False, "why": "may be inherited from " + ", ".join(f"`{b}`" for b in unknown)}
        out.append(i)
    return out


def breaking_entry(changelog):
    """Whether the CHANGELOG's Unreleased section has a Breaking heading
    with something under it."""
    if not changelog:
        return False
    m = re.search(r"^## \[Unreleased\][^\n]*\n(.*?)(?=^## \[|\Z)", changelog, re.M | re.S)
    if not m:
        return False
    section = re.search(r"^###\s+Breaking\s*\n(.*?)(?=^###? |\Z)", m.group(1), re.M | re.S)
    return bool(section and section.group(1).strip())
