"""The frontmatter grammar: what parses, and what is rejected on which line."""

import unittest

import helpers  # noqa: F401  (puts the repo on sys.path)
from shifts_lib.frontmatter import FrontmatterError, parse_document


def plain(nodes):
    """Strip line numbers so expectations read as data."""
    return {
        key: plain(node.value) if isinstance(node.value, dict) else node.value
        for key, node in nodes.items()
    }


def parse(block):
    nodes, _ = parse_document("seat.md", f"---\n{block}\n---\nbody\n")
    return plain(nodes)


class Accepts(unittest.TestCase):
    def test_cases(self):
        cases = {
            "scalar": ("model: opus", {"model": "opus"}),
            "scalar keeps later colons": ("a: b: c", {"a": "b: c"}),
            "flow list": ("a: [x, y]", {"a": ["x", "y"]}),
            "empty flow list": ("a: []", {"a": []}),
            "flow list trailing comma": ("a: [x, ]", {"a": ["x"]}),
            "quoted comma in flow list": ("a: ['x, y', z]", {"a": ["x, y", "z"]}),
            "block list": ("a:\n  - x\n  - y", {"a": ["x", "y"]}),
            "block list with quotes and blanks": ("a:\n  - 'x y'\n\n  -\n  - z", {"a": ["x y", "z"]}),
            "nested map": ("t:\n  b: [x]\n  m:\n    - s.*\nk: v", {"t": {"b": ["x"], "m": ["s.*"]}, "k": "v"}),
            "bare key": ("tools:", {"tools": {}}),
            "bare key then sibling": ("tools:\nk: v", {"tools": {}, "k": "v"}),
            "double quotes": ('a: "x y"', {"a": "x y"}),
            "single quotes": ("a: 'x y'", {"a": "x y"}),
            "empty quotes": ('a: ""', {"a": ""}),
            "other quote inside": ("""a: "it's" """, {"a": "it's"}),
            "comment line": ("# note\na: b", {"a": "b"}),
            "indented comment line": ("t:\n  # note\n  b: c", {"t": {"b": "c"}}),
            "tab before a comment": ("\t# note\na: b", {"a": "b"}),
            "trailing comment": ("a: b # note", {"a": "b"}),
            "hash inside a word": ("a: b#c", {"a": "b#c"}),
            "hash inside quotes": ("a: 'b # c' # note", {"a": "b # c"}),
            "apostrophe is not a quote": ("a: don't # note", {"a": "don't"}),
            "comment after flow list": ("a: [x, y] # note", {"a": ["x", "y"]}),
            "empty block": ("", {}),
        }
        for name, (block, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(parse(block), expected)

    def test_body_and_line_numbers(self):
        nodes, body = parse_document("s", "---\na: b\n\nt:\n  c: d\n---\n\n# Hi\n---\n")
        self.assertEqual(body, "\n# Hi\n---\n")
        self.assertEqual((nodes["a"].line, nodes["t"].line), (2, 4))
        self.assertEqual(nodes["t"].value["c"].line, 5)

    def test_no_frontmatter_is_all_body(self):
        for text in ("", "# Hi\n---\na: b\n---\n"):
            self.assertEqual(parse_document("s", text), ({}, text))

    def test_bom_and_leading_blank_lines_keep_the_frontmatter(self):
        for prefix, line in (("\ufeff", 2), ("\n", 3), ("\n  \r\n", 4), ("\ufeff\n", 3)):
            with self.subTest(repr(prefix)):
                nodes, body = parse_document("s", f"{prefix}---\nextends: core-default\n---\nhi\n")
                self.assertEqual((plain(nodes), body), ({"extends": "core-default"}, "hi\n"))
                self.assertEqual(nodes["extends"].line, line)
                with self.assertRaisesRegex(FrontmatterError, f"line {line}: expected"):
                    parse_document("s", f"{prefix}---\nnonsense\n---\n")
        self.assertEqual(parse_document("s", "\ufeff# Hi\n"), ({}, "# Hi\n"))
        self.assertEqual(parse_document("s", "\n\n"), ({}, "\n\n"))

    def test_crlf_and_padded_fences(self):
        nodes, body = parse_document("s", "--- \r\na: b\r\nc:\r\n  - d\r\n---\r\nhi\r\n")
        self.assertEqual(plain(nodes), {"a": "b", "c": ["d"]})
        self.assertEqual(body, "hi\r\n")


class Rejects(unittest.TestCase):
    def test_cases_name_the_line(self):
        # The block starts on line 2 of the file.
        cases = {
            "no colon": ("a: b\nnonsense", 3, "expected `key: value`"),
            "empty key": (": b", 2, "empty key"),
            "duplicate key": ("a: b\na: c", 3, "duplicate key `a`"),
            "duplicate nested key": ("t:\n  a: b\n  a: c", 4, "duplicate key `a`"),
            "tab indent": ("t:\n\ta: b", 3, "tabs"),
            "tab after spaces": ("t:\n  \ta: b", 3, "tabs"),
            "indented first key": ("  a: b", 2, "unexpected indentation"),
            "indent under a scalar": ("a: b\n  c: d", 3, "unexpected indentation"),
            "uneven nested indent": ("t:\n  a: b\n    c: d", 4, "unexpected indentation"),
            "uneven list indent": ("t:\n  - a\n    - b", 4, "unexpected indentation"),
            "too deep": ("t:\n  a:\n    b: c", 4, "nested too deep"),
            "stray list item": ("- a", 2, "list item"),
            "key inside a list": ("t:\n  - a\n  b: c", 4, "list entry"),
            "unclosed flow list": ("# x\n\na: [b, c", 4, "never closed"),
            "unclosed quote": ('a: "b', 2, "malformed quoted value"),
            "lone quote": ("a: '", 2, "malformed quoted value"),
            "text after a quote": ("a: 'b' c", 2, "malformed quoted value"),
            "two quoted values": ("a: 'b' 'c'", 2, "malformed quoted value"),
            "literal block scalar": ("a: |\n  text", 2, "block scalars"),
            "folded block scalar": ("a: >-", 2, "block scalars"),
            "unclosed quote in a list": ("a:\n  - 'b", 3, "malformed quoted value"),
        }
        for name, (block, line, message) in cases.items():
            with self.subTest(name):
                with self.assertRaises(FrontmatterError) as caught:
                    parse(block)
                self.assertIn(f"seat.md: line {line}: ", str(caught.exception))
                self.assertIn(message, str(caught.exception))

    def test_unclosed_fence(self):
        with self.assertRaisesRegex(FrontmatterError, "never closed"):
            parse_document("s", "---\nextends: core-default\n# Body\n")
        with self.assertRaisesRegex(FrontmatterError, "line 2: .*never closed"):
            parse_document("s", "\n---\nextends: core-default\n")


if __name__ == "__main__":
    unittest.main()
