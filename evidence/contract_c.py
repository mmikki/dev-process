"""The contract delta for a C project (docs/release-process.md, section
15.2): its headers' declarations and macros, read by a small parser of
declarations, not a compiler; and its JSON schemas and YAML interface
documents, compared as data. Only Python's standard library: the YAML is
read by a reader of the subset such documents use, and what it can't read
is said so (C4), never passed.

The adapter's [contract.c]:
    headers = ["include/pkg/*.h"]        # public headers
    exclude = ["include/pkg/private.h"]  # not the API, though matched above
    opaque = ["pkg_state_t"]             # types whose fields aren't the API
    abi = true                           # the layout counts: fields added, arrays resized
    documents = ["api/*.yaml", "api/schemas/**.json"]

C names are global, so a declaration is known by its name, whichever
header holds it.
"""

import json
import re

# --- C -----------------------------------------------------------------------


class Unreadable(Exception):
    pass


def strip_comments(text):
    """The text without comments, strings kept, line breaks kept."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c in "\"'":
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            out.append(text[i : j + 1])
            i = j + 1
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append("\n" * text.count("\n", i, j) or " ")
            i = j
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        else:
            out.append(c)
            i += 1
    return "".join(out)


def norm(text):
    """C text with its spacing made canonical."""
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s*([*(),\[\]])\s*", r"\1", text)
    return re.sub(r"([*,])(?=\w)", r"\1 ", text).replace("( ", "(")


IDENT = re.compile(r"[A-Za-z_]\w*")
KEYWORDS = {
    "const", "volatile", "struct", "union", "enum", "unsigned", "signed", "static", "inline",
    "extern", "restrict", "void", "char", "short", "int", "long", "float", "double", "bool",
}


def param_type(param):
    """A parameter without its name: `const char *topic` → `const char*`."""
    p = norm(param)
    fp = re.match(r"^(.*)\(\*\s*\w*\)(\(.*\))$", p)
    if fp:  # a function pointer
        return f"{fp.group(1)}(*){fp.group(2)}"
    array = re.search(r"(\[[^\]]*\])+$", p)
    suffix = array.group(0) if array else ""
    p = p[: len(p) - len(suffix)] if suffix else p
    words = re.findall(r"[A-Za-z_]\w*|\*|\.\.\.", p)
    if len(words) >= 2 and IDENT.fullmatch(words[-1]) and words[-1] not in KEYWORDS:
        p = p[: p.rfind(words[-1])].rstrip()
    return norm(p) + suffix


def split_top(text, sep):
    """text split at sep where no bracket is open."""
    parts, depth, cur = [], 0, []
    for c in text:
        if c in "({[":
            depth += 1
        elif c in ")}]":
            depth -= 1
        if c == sep and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(c)
    parts.append("".join(cur))
    return [p for p in parts if p.strip()]


def macros_and_code(text):
    """The macros, and the code without preprocessor lines."""
    lines = strip_comments(text).replace("\\\n", " ").split("\n")
    macros, code, last_ifndef = {}, [], None
    for line in lines:
        s = line.strip()
        if not s.startswith("#"):
            code.append(line)
            continue
        code.append("")
        m = re.match(r"#\s*ifndef\s+(\w+)", s)
        if m:
            last_ifndef = m.group(1)
            continue
        m = re.match(r"#\s*define\s+(\w+)(\([^)]*\))?\s*(.*)$", s)
        if not m:
            continue
        name, params, body = m.group(1), m.group(2), norm(m.group(3))
        setting = name == last_ifndef
        last_ifndef = None
        if not body and not params and name.endswith("_H"):
            continue  # an include guard
        old = macros.get(name)
        if old and old[2] != body:
            body = f"{old[2]} | {body}"  # defined in #if and #else
        macros[name] = (setting, norm(params) if params else None, body)
    return macros, "\n".join(code)


X_ITEM = re.compile(r'\b(\w+)\(\s*(\w+)\s*,\s*([^,()]+?)\s*,\s*("(?:[^"\\]|\\.)*")\s*(?:,\s*(\w+)\s*)?\)')


def x_list(params, body):
    """An X-macro list's items, `X(SYMBOL, number, "name"[, VOCABULARY])`,
    or None if the macro isn't one."""
    if not params or not re.fullmatch(r"\(\w+\)", params):
        return None
    p = params[1:-1]
    items = [m for m in X_ITEM.finditer(body) if m.group(1) == p]
    if not items:
        return None
    symbols = [m.group(2) for m in items]
    if len(set(symbols)) == len(symbols):
        return {m.group(2): (m.group(3), m.group(4), m.group(5)) for m in items}
    # A symbol for several items, such as a vocabulary's values: each is
    # known by its symbol and name, and its number is what may change.
    return {f"{m.group(2)} {m.group(4)}": (m.group(3), m.group(5)) for m in items}


def statements(code):
    """Top-level declarations: text up to ';' outside braces, or a function
    definition up to its closing brace. `extern "C" {` is see-through."""
    out, cur, depth, i, n = [], [], 0, 0, len(code)
    while i < n:
        c = code[i]
        if c == "{" and depth == 0 and re.fullmatch(r'\s*extern\s+"C"\s*', "".join(cur)):
            cur = []
        elif c == "}" and depth == 0:
            cur = []  # the end of extern "C"
        elif c == "{":
            depth += 1
            cur.append(c)
        elif c == "}":
            depth -= 1
            cur.append(c)
            text = "".join(cur)
            aggregate = text.lstrip().startswith(("typedef", "struct", "union", "enum"))
            if depth == 0 and re.search(r"\)\s*\{", text) and not aggregate:
                out.append(text)
                cur = []
        elif c == ";" and depth == 0:
            out.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        i += 1
    if "".join(cur).strip():
        raise Unreadable("a declaration without its end: " + norm("".join(cur))[:60])
    return [norm(s) for s in out if s.strip()]


def fields(body, owner, opaque):
    """A struct's or union's fields, in order: name → (position, type)."""
    out = {}
    if opaque:
        return out
    for i, decl in enumerate(split_top(body, ";")):
        d = norm(decl)
        nested = re.match(r"^(struct|union)\s*(\w*)\s*\{(.*)\}\s*(\w*)$", d)
        if nested:
            name = nested.group(4) or f"({nested.group(1)} {i})"
            out[name] = (i, f"{nested.group(1)}{{{norm(nested.group(3))}}}")
            continue
        fp = re.match(r"^(.*?)\(\s*\*\s*(\w+)\s*\)\s*\((.*)\)$", d)
        if fp:  # a function pointer
            ret, name, params = fp.groups()
            sig = signature(ret, params)
            out[name] = (i, f"{sig[0]}(*)({', '.join(sig[1])})")
            continue
        names = [x.strip() for x in split_top(d, ",")]
        first = names[0]
        m = re.match(r"^(.*?)(\w+)\s*((?:\[[^\]]*\])*)\s*(?::\s*\d+)?$", first)
        if not m:
            raise Unreadable(f"a field of {owner}: {d}")
        base = m.group(1).strip()
        out[m.group(2)] = (i, norm(base + m.group(3)))
        for extra in names[1:]:
            e = re.match(r"^(\**)\s*(\w+)\s*((?:\[[^\]]*\])*)$", extra)
            if not e:
                raise Unreadable(f"a field of {owner}: {d}")
            out[e.group(2)] = (i, norm(base.rstrip("*") + e.group(1) + e.group(3)))
    return out


def enum_values(body):
    out, value = {}, -1
    for entry in split_top(body, ","):
        if re.fullmatch(r"\s*\w+\(\w+\)\s*", entry):
            # Values generated from an X-macro list, compared as the list.
            value = norm(entry)
            continue
        m = re.match(r"^\s*(\w+)\s*(?:=\s*(.+?))?\s*$", entry)
        if not m:
            raise Unreadable(f"an enum's value: {norm(entry)}")
        expr = m.group(2)
        if expr is None:
            value = value + 1 if isinstance(value, int) else f"{value}+1"
        else:
            try:
                value = int(expr.rstrip("uUlL"), 0)
            except ValueError:
                value = norm(expr)
        out[m.group(1)] = value
    return out


FUNCTION = re.compile(r"^((?:static\s+inline\s+|static\s+|inline\s+|extern\s+)*)(.*?)\b(\w+)\s*\((.*?)\)\s*(\{.*\})?$")


def c_api(text, opaque=()):
    """One header's items: key → (kind, detail)."""
    macros, code = macros_and_code(text)
    items = {}
    for name, (setting, params, body) in macros.items():
        listed = x_list(params, body)
        if listed is not None:
            for sym, value in listed.items():
                items[f"{name} {sym}"] = ("list item", value)
        elif params is not None:
            items[f"macro {name}"] = ("function macro", (params, body))
        else:
            items[f"{'setting' if setting else 'macro'} {name}"] = ("setting" if setting else "macro", body)

    for s in statements(code):
        aggregate = re.match(r"^(typedef\s+)?(struct|union|enum)\s*(\w*)\s*\{(.*)\}\s*(.*)$", s)
        if aggregate:
            typedef, kind, tag, body, after = aggregate.groups()
            name = IDENT.match(after.lstrip("* ")).group(0) if typedef and after else (tag or None)
            if name is None:
                raise Unreadable(f"an anonymous {kind}")
            if kind == "enum":
                items[f"type {name}"] = ("type", "enum")
                for const, value in enum_values(body).items():
                    items[f"enum value {const}"] = ("enum value", value)
            else:
                items[f"type {name}"] = ("type", kind)
                for field, detail in fields(body, name, name in opaque or tag in opaque).items():
                    items[f"field {name}.{field}"] = ("field", detail)
            if typedef and tag and tag != name:
                items[f"type {kind} {tag}"] = ("type", kind)
            continue
        if re.match(r"^(struct|union|enum)\s+\w+$", s):
            continue  # a forward declaration
        fp = re.match(r"^typedef\s+(.*?)\(\s*\*\s*(\w+)\s*\)\s*\((.*)\)$", s)
        if fp:
            ret, name, params = fp.groups()
            items[f"type {name}"] = ("function type", signature(ret, params))
            continue
        alias = re.match(r"^typedef\s+(.*?)(\w+)\s*((?:\[[^\]]*\])*)$", s)
        if alias:
            items[f"type {alias.group(2)}"] = ("alias", norm(alias.group(1) + alias.group(3)))
            continue
        func = re.match(FUNCTION, s)
        if func and "=" not in func.group(2):
            ret = func.group(2)
            if ret.strip():
                items[f"function {func.group(3)}"] = ("function", signature(ret, func.group(4)))
                continue
        var = re.match(r"^extern\s+(.*?)(\w+)\s*((?:\[[^\]]*\])*)$", s)
        if var:
            items[f"variable {var.group(2)}"] = ("variable", norm(var.group(1) + var.group(3)))
            continue
        raise Unreadable(f"a declaration: {s[:80]}")
    return items


def signature(ret, params):
    ps = split_top(params, ",")
    return (norm(ret), tuple(param_type(p) for p in ps) if norm(params) not in ("", "void") else ("void",))


def without_const(value):
    return re.sub(r"\bconst\s*", "", json.dumps(value))


def compare_c(before, after, abi=False):
    """With abi, the layout counts too: a field added anywhere, or an
    array sized by a macro whose value changed, breaks code built against
    the old headers."""
    out = []
    for key in sorted(before.keys() | after.keys()):
        b, a = before.get(key), after.get(key)
        if b == a:
            continue
        if b is None:
            grows = abi and a[0] == "field"
            out.append({"key": key, "change": "added", "breaks": grows, "why": "the type grows" if grows else ""})
            continue
        if a is None:
            out.append({"key": key, "change": "removed", "breaks": True, "why": ""})
            continue
        kind = a[0]
        if b[0] != a[0]:
            breaks, why = True, f"{b[0]} → {a[0]}"
        elif kind in ("setting", "macro"):
            breaks, why = False, f"{b[1]} → {a[1]}"
        elif kind == "function macro":
            breaks = b[1][0] != a[1][0]
            why = f"{b[1][0]} → {a[1][0]}" if breaks else "its body"
        elif kind == "field":
            (bi, bt), (ai, at) = b[1], a[1]
            if bt == at:
                continue  # moved only: one item for its type, below
            breaks, why = True, f"{bt} → {at}"
        elif kind in ("function", "function type", "alias", "variable"):
            # Only `const` added or removed: what the caller passes still fits.
            breaks = without_const(b[1]) != without_const(a[1])
            why = f"{fmt(b[1])} → {fmt(a[1])}"
        else:  # an enum's value, a list item's number or name, a type's kind
            breaks, why = True, f"{fmt(b[1])} → {fmt(a[1])}"
        out.append({"key": key, "change": "changed", "breaks": breaks, "why": why})
    # Fields moved, by one inserted or removed before them, or reordered:
    # one item for the type, as an initializer that lists every field
    # breaks.
    moved = {}
    for key in sorted(before.keys() & after.keys()):
        b, a = before[key], after[key]
        if b[0] == a[0] == "field" and b[1][0] != a[1][0]:
            moved.setdefault(key[len("field ") :].split(".")[0], []).append(key.rsplit(".", 1)[1])
    for owner, names in moved.items():
        out.append({
            "key": f"type {owner}",
            "change": "changed",
            "breaks": True,
            "why": f"fields moved: {', '.join(names[:5])}{', …' if len(names) > 5 else ''}",
        })
    if abi:
        resized = {k[len("macro ") :]: (before[k][1], after[k][1]) for k in before.keys() & after.keys()
                   if k.startswith("macro ") and before[k][0] == after[k][0] == "macro" and before[k] != after[k]}
        for key in sorted(before.keys() & after.keys()):
            if not key.startswith("field ") or before[key] != after[key]:
                continue
            for macro, (old, new) in resized.items():
                if re.search(rf"\[[^\]]*\b{re.escape(macro)}\b", after[key][1][1]):
                    out.append({"key": key, "change": "changed", "breaks": True,
                                "why": f"its size follows {macro}: {old} → {new}"})
                    break
    # A type added or removed stands for its fields.
    whole = {i["key"][len("type ") :] for i in out if i["key"].startswith("type ") and i["change"] != "changed"}
    return [i for i in out if not (i["key"].startswith("field ") and i["key"][6:].split(".")[0] in whole)]


def fmt(value):
    if isinstance(value, tuple) and len(value) == 2 and isinstance(value[1], tuple):
        return f"{value[0]}({', '.join(value[1])})"
    if isinstance(value, tuple):
        return ", ".join(str(v) for v in value if v is not None)
    return str(value)


# --- YAML: the subset interface documents use --------------------------------


def yaml_load(text):
    """Block mappings and sequences, plain and quoted scalars, block scalars
    (| and >), flow collections, comments. Anchors, aliases, tags and
    several documents raise Unreadable."""
    lines = []
    for raw in text.split("\n"):
        if raw.strip() in ("---",) and lines:
            raise Unreadable("several documents")
        lines.append(raw)
    parser = _Yaml(lines)
    value = parser.block(0)
    parser.skip_blank()
    if parser.i < len(parser.lines):
        raise Unreadable(f"line {parser.i + 1}: {parser.lines[parser.i].strip()[:40]}")
    return value


class _Yaml:
    def __init__(self, lines):
        self.lines, self.i = lines, 0

    def skip_blank(self):
        while self.i < len(self.lines):
            s = self.lines[self.i].strip()
            if s and not s.startswith("#") and s != "---":
                return
            self.i += 1

    def indent(self, line):
        return len(line) - len(line.lstrip(" "))

    def block(self, min_indent):
        self.skip_blank()
        if self.i >= len(self.lines):
            return None
        line = self.lines[self.i]
        ind = self.indent(line)
        if ind < min_indent:
            return None
        if line.strip().startswith("- ") or line.strip() == "-":
            return self.sequence(ind)
        return self.mapping(ind)

    def mapping(self, ind):
        out = {}
        while True:
            self.skip_blank()
            if self.i >= len(self.lines):
                return out
            line = self.lines[self.i]
            if self.indent(line) != ind or line.strip().startswith("- "):
                if self.indent(line) > ind:
                    raise Unreadable(f"line {self.i + 1}: unexpected indentation")
                return out
            key, rest = self.split_key(line.strip())
            self.i += 1
            out[key] = self.value(rest, ind)

    def sequence(self, ind):
        out = []
        while True:
            self.skip_blank()
            if self.i >= len(self.lines):
                return out
            line = self.lines[self.i]
            s = line.strip()
            if self.indent(line) != ind or not (s.startswith("- ") or s == "-"):
                return out
            rest = s[1:].strip()
            if rest and self.key_like(rest):
                # "- key: value" opens a mapping at the item's indentation.
                self.lines[self.i] = " " * (ind + 2) + rest
                out.append(self.mapping(ind + 2))
            else:
                self.i += 1
                out.append(self.value(rest, ind))

    def key_like(self, s):
        return bool(re.match(r"""^(?:"[^"]*"|'[^']*'|[^\s"'{\[#][^:#]*?):(?:\s|$)""", s))

    def split_key(self, s):
        m = re.match(r"""^("[^"]*"|'[^']*'|[^:#]+?)\s*:(?:\s+(.*))?$""", s)
        if not m:
            raise Unreadable(f"line {self.i + 1}: {s[:40]}")
        return self.scalar(m.group(1)), (m.group(2) or "").strip()

    def value(self, rest, ind):
        rest = self.strip_comment(rest)
        if rest in ("|", "|-", "|+", ">", ">-", ">+"):
            return self.block_scalar(ind, rest[0] == ">")
        if rest.startswith(("&", "*", "!")):
            raise Unreadable(f"line {self.i}: anchors, aliases and tags aren't read")
        if not rest:
            return self.block(ind + 1)
        if rest[0] in "[{":
            # A flow collection may go on over the next lines.
            while self.unbalanced(rest) and self.i < len(self.lines):
                rest += " " + self.lines[self.i].strip()
                self.i += 1
            return self.flow(rest)
        return self.scalar(rest)

    def unbalanced(self, s):
        depth, quote = 0, None
        for c in s:
            if quote:
                quote = None if c == quote else quote
            elif c in "'\"":
                quote = c
            elif c in "[{":
                depth += 1
            elif c in "]}":
                depth -= 1
        return depth > 0

    def strip_comment(self, s):
        if s.startswith(("'", '"')):
            return s
        return re.split(r"\s+#", s, maxsplit=1)[0].strip()

    def block_scalar(self, ind, folded):
        out = []
        while self.i < len(self.lines):
            line = self.lines[self.i]
            if line.strip() and self.indent(line) <= ind:
                break
            out.append(line.strip())
            self.i += 1
        return (" " if folded else "\n").join(out).strip()

    def flow(self, text):
        # Flow collections become JSON: quote the bare words, then parse.
        if any(c in text for c in "&*!"):
            raise Unreadable(f"line {self.i}: {text[:40]}")
        tokens = re.findall(r"""\s+|'[^']*'|"(?:[^"\\]|\\.)*"|[\[\]{},:]|[^\[\]{},:\s'"][^\[\]{},:]*""", text)
        out = []
        for t in tokens:
            s = t.strip()
            if not s:
                continue
            if s in "[]{},:":
                out.append(s)
            elif s.startswith("'"):
                out.append(json.dumps(s[1:-1]))
            elif s.startswith('"'):
                out.append(s)
            else:
                out.append(json.dumps(self.scalar(s)))
        try:
            return json.loads("".join(out))
        except json.JSONDecodeError as e:
            raise Unreadable(f"line {self.i}: {text[:40]}") from e

    def scalar(self, s):
        s = s.strip()
        if len(s) >= 2 and s[0] == s[-1] and s[0] in "'\"":
            return s[1:-1]
        if s in ("true", "false"):
            return s == "true"
        if s in ("null", "~"):
            return None
        if re.fullmatch(r"-?\d+", s):
            return int(s)
        if re.fullmatch(r"-?\d+\.\d+", s):
            return float(s)
        return s


# --- Documents: JSON schemas and interface documents --------------------------

# Words for people, not the contract.
PROSE = {"description", "title", "summary", "examples", "example", "$comment", "externalDocs", "tags"}
LOWER = {"minimum", "exclusiveMinimum", "minLength", "minItems", "minProperties"}
UPPER = {"maximum", "exclusiveMaximum", "maxLength", "maxItems", "maxProperties"}
SOFT = {"default", "version", "$id", "$schema", "info"}


def leaves(value, path=""):
    """A document as paths: a leaf's value, and each container's path
    (value None). A list of scalars gives one path per element."""
    out = {}
    if isinstance(value, dict):
        out[path or "/"] = None
        for k, v in value.items():
            if k in PROSE or (not path and k == "info") or str(k).startswith("x-"):
                continue
            out.update(leaves(v, f"{path}/{k}"))
    elif isinstance(value, list):
        if all(not isinstance(v, (dict, list)) for v in value):
            out[path] = None
            for v in value:
                out[f"{path}[]={json.dumps(v)}"] = True
        else:
            out[path] = None
            for i, v in enumerate(value):
                out.update(leaves(v, f"{path}/{i}"))
    else:
        out[path] = value
    return out


def compare_documents(name, before, after):
    """Paths added, changed and removed, and whether each breaks a reader
    or a writer of the documents."""
    b, a = leaves(before) if before is not None else {}, leaves(after) if after is not None else {}
    out = []
    added = sorted(k for k in a if k not in b)
    removed = sorted(k for k in b if k not in a)

    def top(paths, others):
        # Only the outermost new or gone path: a schema added is one item.
        keep = []
        for p in paths:
            parent = p.rsplit("/", 1)[0] if "/" in p.lstrip("/") else "/"
            if p.endswith("]=") or "[]=" in p:
                parent = p.split("[]=")[0]
            if parent in others or parent == p:
                keep.append(p)
        return keep

    for p in top(added, b):
        required = "/required[]=" in p
        out.append({"key": f"{name}: {p}", "change": "added", "breaks": required,
                    "why": "a required property" if required else ""})
    for p in top(removed, a):
        out.append({"key": f"{name}: {p}", "change": "removed", "breaks": True, "why": ""})
    for p in sorted(k for k in a if k in b and a[k] != b[k] and a[k] is not None and b[k] is not None):
        word = p.rsplit("/", 1)[-1]
        if word in LOWER and isinstance(a[p], (int, float)) and isinstance(b[p], (int, float)):
            breaks = a[p] > b[p]
        elif word in UPPER and isinstance(a[p], (int, float)) and isinstance(b[p], (int, float)):
            breaks = a[p] < b[p]
        else:
            breaks = word not in SOFT
        out.append({"key": f"{name}: {p}", "change": "changed", "breaks": breaks,
                    "why": f"{json.dumps(b[p])} → {json.dumps(a[p])}"})
    return out


def load_document(path, text):
    if text is None:
        return None
    if path.endswith(".json"):
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            raise Unreadable(str(e)) from e
    return yaml_load(text)


# --- The delta -----------------------------------------------------------------


class CContract:
    def __init__(self, data, glob_regex):
        self.headers = [glob_regex(p) for p in data.get("headers", [])]
        self.documents = [glob_regex(p) for p in data.get("documents", [])]
        self.opaque = set(data.get("opaque", []))
        self.exclude = [glob_regex(p) for p in data.get("exclude", [])]
        self.abi = bool(data.get("abi", False))

    def watches(self, path):
        if any(p.match(path) for p in self.exclude):
            return False
        return self.is_header(path) or any(p.match(path) for p in self.documents)

    def is_header(self, path):
        return any(p.match(path) for p in self.headers) and not any(p.match(path) for p in self.exclude)

    def extra_paths(self):
        return []

    def delta(self, sources, heads=None):
        unread = []
        before, after, items = {}, {}, []
        for path, (old, new) in sorted(sources.items()):
            if self.is_header(path):
                for text, side in ((old, before), (new, after)):
                    if text is None:
                        continue
                    try:
                        side.update(c_api(text, self.opaque))
                    except Unreadable:
                        if path not in unread:
                            unread.append(path)
                continue
            try:
                items += compare_documents(path, load_document(path, old), load_document(path, new))
            except Unreadable:
                unread.append(path)
        changes = compare_c(before, after, self.abi)
        gone = [i for i in changes if i["change"] == "removed"]
        if gone and heads is not None:
            # A declaration moved to a header this change didn't touch.
            everywhere = {}
            for path, text in heads().items():
                if self.is_header(path) and path not in sources:
                    try:
                        everywhere.update(c_api(text, self.opaque))
                    except Unreadable:
                        continue
            moved = {i["key"] for i in gone if i["key"] in everywhere and everywhere[i["key"]] == before.get(i["key"])}
            changes = [i for i in changes if i["key"] not in moved]
        return changes + items, unread
