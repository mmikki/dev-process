"""The C contract delta: made-up headers, JSON schemas and YAML documents,
before and after."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "evidence"))
import contract_c as cc  # noqa: E402
import pack  # noqa: E402

HEADER = """
/* The API. */
#ifndef PKG_H
#define PKG_H

#ifdef __cplusplus
extern "C" {
#endif

#define PKG_VERSION "1.0.0"   // the version
#define PKG_SLOTS 4

#ifndef PKG_QUEUE_LEN
#define PKG_QUEUE_LEN 8
#endif

typedef struct pkg pkg_t;
struct pkg_mem;

typedef enum {
    PKG_OK,
    PKG_E_ARG = -2,
    PKG_E_FULL
} pkg_status_t;

typedef void (*pkg_event_fn)(void *ctx, int event);

typedef struct {
    const char *host;
    uint16_t port;
    uint32_t stalls[PKG_SLOTS];
    pkg_status_t (*check)(void *ctx, const char *name);
    union {
        int a;
        float b;
    } value;
} pkg_config_t;

pkg_status_t pkg_init(pkg_t *c, const pkg_config_t *cfg);
size_t pkg_count(const pkg_t *c, char *out, size_t n);
extern const char pkg_name[];

static inline int pkg_ready(const pkg_t *c) { return c != 0; }

#define PKG_EVENTS(X) \\
    X(PKG_EV_UP, 1, "up") \\
    X(PKG_EV_DOWN, 2, "down")

#define PKG_VALUES(X) \\
    X(PKG_VOCAB_STATE, 0, "idle") \\
    X(PKG_VOCAB_STATE, 1, "busy")

#ifdef __cplusplus
}
#endif
#endif
"""


def changed(old, new, abi=False, opaque=()):
    items = cc.compare_c(cc.c_api(old, opaque), cc.c_api(new, opaque), abi)
    return [(i["key"], i["change"], i["breaks"]) for i in items]


class Reading(unittest.TestCase):
    def test_the_header_is_read_whole(self):
        items = cc.c_api(HEADER)
        self.assertEqual(items["macro PKG_VERSION"], ("macro", '"1.0.0"'))
        self.assertEqual(items["setting PKG_QUEUE_LEN"], ("setting", "8"))
        self.assertEqual(items["enum value PKG_E_ARG"], ("enum value", -2))
        self.assertEqual(items["enum value PKG_E_FULL"], ("enum value", -1))
        self.assertEqual(items["type pkg_t"], ("alias", "struct pkg"))
        self.assertEqual(items["type pkg_event_fn"], ("function type", ("void", ("void*", "int"))))
        self.assertEqual(items["function pkg_init"], ("function", ("pkg_status_t", ("pkg_t*", "const pkg_config_t*"))))
        self.assertEqual(items["function pkg_ready"][0], "function")
        self.assertEqual(items["variable pkg_name"], ("variable", "const char[]"))
        self.assertEqual(items["field pkg_config_t.stalls"], ("field", (2, "uint32_t[PKG_SLOTS]")))
        self.assertEqual(items["field pkg_config_t.check"], ("field", (3, "pkg_status_t(*)(void*, const char*)")))
        self.assertEqual(items["field pkg_config_t.value"][1][0], 4)
        self.assertEqual(items["PKG_EVENTS PKG_EV_DOWN"], ("list item", ("2", '"down"', None)))
        self.assertEqual(items['PKG_VALUES PKG_VOCAB_STATE "busy"'], ("list item", ("1", None)))
        self.assertNotIn("macro PKG_H", items)

    def test_a_declaration_it_cannot_read_is_said_so(self):
        with self.assertRaises(cc.Unreadable):
            cc.c_api("int x = 3;")
        with self.assertRaises(cc.Unreadable):
            cc.c_api("void f(int a")

    def test_an_opaque_type_shows_no_fields(self):
        items = cc.c_api(HEADER, opaque={"pkg_config_t"})
        self.assertIn("type pkg_config_t", items)
        self.assertFalse([k for k in items if k.startswith("field pkg_config_t.")])


class Comparing(unittest.TestCase):
    def test_nothing_changed(self):
        self.assertEqual(changed(HEADER, HEADER), [])

    def test_a_parameter_renamed_is_no_change(self):
        self.assertEqual(changed(HEADER, HEADER.replace("pkg_t *c, const", "pkg_t *client, const")), [])

    def test_const_added_to_a_parameter_does_not_break(self):
        new = HEADER.replace("char *out, size_t n", "const char *out, size_t n")
        self.assertEqual(changed(HEADER, new), [("function pkg_count", "changed", False)])

    def test_a_parameter_type_changed_or_a_function_removed_breaks(self):
        init = "pkg_status_t pkg_init(pkg_t *c, const pkg_config_t *cfg);"
        new = HEADER.replace("size_t n);", "uint32_t n);").replace(init, "")
        self.assertEqual(changed(HEADER, new), [
            ("function pkg_count", "changed", True),
            ("function pkg_init", "removed", True),
        ])

    def test_an_enum_value_renumbered_breaks_and_one_appended_does_not(self):
        new = HEADER.replace("PKG_E_FULL\n", "PKG_E_FULL,\n    PKG_E_TIMEOUT\n")
        self.assertEqual(changed(HEADER, new), [("enum value PKG_E_TIMEOUT", "added", False)])
        new = HEADER.replace("PKG_OK,", "PKG_OK,\n    PKG_E_NEW,").replace("PKG_E_ARG = -2", "PKG_E_ARG")
        self.assertIn(("enum value PKG_E_ARG", "changed", True), changed(HEADER, new))

    def test_a_setting_or_macro_value_changed_does_not_break(self):
        new = HEADER.replace("#define PKG_QUEUE_LEN 8", "#define PKG_QUEUE_LEN 16").replace('"1.0.0"', '"1.1.0"')
        self.assertEqual(changed(HEADER, new), [
            ("macro PKG_VERSION", "changed", False),
            ("setting PKG_QUEUE_LEN", "changed", False),
        ])

    def test_a_field_appended_is_an_addition_and_with_abi_breaks(self):
        new = HEADER.replace("    } value;\n", "    } value;\n    bool retain;\n")
        self.assertEqual(changed(HEADER, new), [("field pkg_config_t.retain", "added", False)])
        self.assertEqual(changed(HEADER, new, abi=True), [("field pkg_config_t.retain", "added", True)])

    def test_a_field_inserted_moves_the_rest_as_one_item(self):
        new = HEADER.replace("    uint16_t port;\n", "    uint16_t port;\n    bool tls;\n")
        self.assertEqual(changed(HEADER, new), [
            ("field pkg_config_t.tls", "added", False),
            ("type pkg_config_t", "changed", True),
        ])

    def test_a_field_type_changed_breaks(self):
        new = HEADER.replace("uint16_t port;", "uint32_t port;")
        self.assertEqual(changed(HEADER, new), [("field pkg_config_t.port", "changed", True)])

    def test_with_abi_an_array_follows_its_macro(self):
        new = HEADER.replace("#define PKG_SLOTS 4", "#define PKG_SLOTS 5")
        self.assertEqual(changed(HEADER, new), [("macro PKG_SLOTS", "changed", False)])
        self.assertEqual(changed(HEADER, new, abi=True), [
            ("macro PKG_SLOTS", "changed", False),
            ("field pkg_config_t.stalls", "changed", True),
        ])

    def test_a_type_removed_stands_for_its_fields(self):
        start = HEADER.index("typedef struct {")
        end = HEADER.index("} pkg_config_t;") + len("} pkg_config_t;")
        new = HEADER[:start] + HEADER[end:]
        self.assertEqual(changed(HEADER, new), [("type pkg_config_t", "removed", True)])

    def test_a_list_item_renumbered_breaks_and_a_value_appended_does_not(self):
        new = HEADER.replace('X(PKG_EV_DOWN, 2, "down")', 'X(PKG_EV_DOWN, 3, "down")')
        self.assertEqual(changed(HEADER, new), [("PKG_EVENTS PKG_EV_DOWN", "changed", True)])
        busy = 'X(PKG_VOCAB_STATE, 1, "busy")'
        new = HEADER.replace(busy, busy + ' \\\n    X(PKG_VOCAB_STATE, 2, "held")')
        self.assertEqual(changed(HEADER, new), [('PKG_VALUES PKG_VOCAB_STATE "held"', "added", False)])


class Yaml(unittest.TestCase):
    def test_the_subset(self):
        text = """
asyncapi: 3.0.0   # the version
info:
  title: 'a: title'
  description: |
    Two
    lines.
channels:
  register:
    address: d2c/{serial}/register
    messages:
      registration:
        $ref: '#/components/messages/registration'
operations:
  send:
    action: send
    messages:
      - $ref: '#/a'
      - $ref: '#/b'
    tags: [one, "two"]
    example: { v: 1, time: '2026-12-08T10:00:00Z',
      ok: true }
"""
        d = cc.yaml_load(text)
        self.assertEqual(d["asyncapi"], "3.0.0")
        self.assertEqual(d["info"]["title"], "a: title")
        self.assertEqual(d["info"]["description"], "Two\nlines.")
        registration = d["channels"]["register"]["messages"]["registration"]
        self.assertEqual(registration["$ref"], "#/components/messages/registration")
        self.assertEqual(d["operations"]["send"]["messages"], [{"$ref": "#/a"}, {"$ref": "#/b"}])
        self.assertEqual(d["operations"]["send"]["tags"], ["one", "two"])
        self.assertEqual(d["operations"]["send"]["example"], {"v": 1, "time": "2026-12-08T10:00:00Z", "ok": True})

    def test_what_it_does_not_read_is_said_so(self):
        for text in ("a: &x 1\nb: *x\n", "a: 1\n---\nb: 2\n", "a:\n  b: 1\n    c: 2\n"):
            with self.subTest(text=text), self.assertRaises(cc.Unreadable):
                cc.yaml_load(text)


SCHEMA = {
    "type": "object",
    "description": "prose",
    "required": ["v", "serial"],
    "properties": {
        "v": {"const": 1},
        "serial": {"type": "string", "maxLength": 64},
        "state": {"enum": ["held", "stored"]},
        "n": {"type": "integer", "minimum": 0},
    },
}


def doc(**changes):
    import copy

    d = copy.deepcopy(SCHEMA)
    for path, value in changes.items():
        *parents, last = path.split("__")
        node = d
        for p in parents:
            node = node[p]
        if value is None:
            del node[last]
        else:
            node[last] = value
    return d


def compared(old, new):
    return [(i["key"].split(": ", 1)[1], i["change"], i["breaks"]) for i in cc.compare_documents("s.json", old, new)]


class Documents(unittest.TestCase):
    def test_prose_does_not_count(self):
        self.assertEqual(compared(SCHEMA, doc(description="other words")), [])

    def test_a_property_added_is_one_addition(self):
        new = doc(properties__extra={"type": "object", "properties": {"a": {"type": "string"}}})
        self.assertEqual(compared(SCHEMA, new), [("/properties/extra", "added", False)])

    def test_a_property_removed_or_made_required_breaks(self):
        self.assertEqual(compared(SCHEMA, doc(properties__n=None)), [("/properties/n", "removed", True)])
        self.assertEqual(compared(SCHEMA, doc(required=["v", "serial", "n"])), [('/required[]="n"', "added", True)])

    def test_an_enum_value_removed_breaks_and_added_does_not(self):
        self.assertEqual(compared(SCHEMA, doc(properties__state={"enum": ["held"]})), [
            ('/properties/state/enum[]="stored"', "removed", True),
        ])
        self.assertEqual(compared(SCHEMA, doc(properties__state={"enum": ["held", "stored", "lost"]})), [
            ('/properties/state/enum[]="lost"', "added", False),
        ])

    def test_limits_break_when_they_narrow(self):
        self.assertEqual(compared(SCHEMA, doc(properties__n={"type": "integer", "minimum": 1})), [
            ("/properties/n/minimum", "changed", True),
        ])
        self.assertEqual(compared(SCHEMA, doc(properties__serial={"type": "string", "maxLength": 128})), [
            ("/properties/serial/maxLength", "changed", False),
        ])

    def test_a_type_changed_breaks(self):
        self.assertEqual(compared(SCHEMA, doc(properties__serial={"type": "integer", "maxLength": 64})), [
            ("/properties/serial/type", "changed", True),
        ])

    def test_a_new_file_is_one_item(self):
        self.assertEqual(compared(None, SCHEMA), [("/", "added", False)])
        self.assertEqual(compared(SCHEMA, None), [("/", "removed", True)])


class Delta(unittest.TestCase):
    CONFIG = pack.Config({
        "contract": {"c": {
            "headers": ["include/pkg/*.h"],
            "exclude": ["include/pkg/private.h"],
            "documents": ["api/**.json", "api/*.yaml"],
            "abi": True,
        }},
    })

    def test_the_part_watches_its_files_but_not_the_excluded(self):
        c = self.CONFIG.c
        self.assertTrue(c.watches("include/pkg/pkg.h"))
        self.assertFalse(c.watches("include/pkg/private.h"))
        self.assertTrue(c.watches("api/schemas/a.json"))
        self.assertFalse(c.watches("src/pkg.c"))

    def test_a_declaration_moved_to_another_header_is_unchanged(self):
        moved = "pkg_status_t pkg_init(pkg_t *c, const pkg_config_t *cfg);"
        sources = {"include/pkg/pkg.h": (HEADER, HEADER.replace(moved, ""))}
        heads = {"include/pkg/pkg.h": HEADER.replace(moved, ""), "include/pkg/init.h": f"#include \"pkg.h\"\n{moved}\n"}
        items, unread = self.CONFIG.c.delta(sources, lambda: heads)
        self.assertEqual((items, unread), ([], []))
        items, _ = self.CONFIG.c.delta(sources, lambda: {})
        self.assertEqual([i["key"] for i in items], ["function pkg_init"])

    def test_a_file_it_cannot_read_is_not_read_not_passed(self):
        sources = {"include/pkg/pkg.h": (HEADER, "int x = 3;"), "api/a.yaml": ("a: 1", "a: &x 1")}
        items, unread = self.CONFIG.c.delta(sources)
        self.assertEqual(unread, ["api/a.yaml", "include/pkg/pkg.h"])

    def test_headers_and_documents_together(self):
        sources = {
            "include/pkg/pkg.h": (HEADER, HEADER.replace("uint16_t port;", "uint16_t port;\n    bool tls;")),
            "api/a.yaml": ("channels:\n  up:\n    address: d2c/up\n", "channels:\n  up:\n    address: d2c/up2\n"),
        }
        items, _ = self.CONFIG.c.delta(sources)
        self.assertEqual([(i["key"], i["breaks"]) for i in items], [
            ("field pkg_config_t.tls", True),
            ("type pkg_config_t", True),
            ("api/a.yaml: /channels/up/address", True),
        ])


if __name__ == "__main__":
    unittest.main()
