"""Seat parsing, `extends:` folding, overlays, and Claude tool mapping."""

import unittest

from helpers import ROOT, TempCase
from shifts_lib import ShiftsError
from shifts_lib.frontmatter import FrontmatterError
from shifts_lib.resolve import SeatStore, claude_tools, parse_seat, validate_name


def seat(block, body="body"):
    return f"---\n{block}\n---\n{body}\n"


class ParseSeat(unittest.TestCase):
    def test_reads_every_key(self):
        text = seat(
            "name: ada\ndescription: d\nextends: p\nruntime: codex\nmodel: m\n"
            "tools:\n  builtin: [read]\n  mcp: memory.*\n"
            "disallowed:\n  builtin:\n    - bash\n"
            "hooks:\n  pre_work: /a\n  post_work:\n  timeout_secs: 30"
        )
        self.assertEqual(
            parse_seat("x", "x.md", text).keys,
            {
                "name": "ada",
                "description": "d",
                "extends": "p",
                "runtime": "codex",
                "model": "m",
                "tools": {"builtin": ["read"], "mcp": ["memory.*"]},
                "disallowed": {"builtin": ["bash"], "mcp": []},
                "hooks": {"pre_work": "/a", "post_work": "", "timeout_secs": "30"},
            },
        )

    def test_blank_scalars_are_undeclared(self):
        self.assertEqual(parse_seat("x", "x.md", seat('model: ""\nextends:')).keys, {})

    def test_rejections_name_the_line(self):
        cases = {
            "unknown top-level key": ("model: m\nextend: p", 3, "unknown key `extend`"),
            "unknown tools key": ("tools:\n  builtins: [read]", 3, "unknown `tools` key `builtins`"),
            "unknown disallowed key": ("disallowed:\n  x: y", 3, "unknown `disallowed` key `x`"),
            "unknown hooks key": ("hooks:\n  post_work: a\n  pre-work: b", 4, "unknown `hooks` key `pre-work`"),
            "tools as a value": ("tools: read", 2, "`tools` expects"),
            "hooks as a list": ("hooks: [a]", 2, "`hooks` expects"),
            "model as a list": ("model: [a]", 2, "`model` expects a single value"),
            "hook as a list": ("hooks:\n  pre_work: [a]", 3, "`pre_work` expects a single value"),
            "unknown runtime": ("model: m\nruntime: abacus", 3, "unknown runtime `abacus`"),
            "bad timeout": ("hooks:\n  timeout_secs: -1", 3, "`timeout_secs` expects a whole number"),
            "unknown builtin tool": ("tools:\n  builtin: [read, reed]", 3, "unknown builtin tool `reed`"),
            "malformed mcp tool": ("tools:\n  mcp: [memory]", 3, "malformed mcp tool `memory`"),
            "unknown disallowed builtin": ("disallowed:\n  builtin: nope", 3, "unknown builtin tool `nope`"),
        }
        for name, (block, line, message) in cases.items():
            with self.subTest(name):
                with self.assertRaises(FrontmatterError) as caught:
                    parse_seat("x", "x.md", seat(block))
                self.assertIn(f"x.md: line {line}: {message}", str(caught.exception))


class Resolve(TempCase):
    def store(self, core, overlay=None):
        for name, text in core.items():
            self.write(f"core/{name}.md", text)
        if overlay is None:
            return SeatStore(self.tmp / "core")
        for name, text in overlay.items():
            self.write(f"overlay/{name}.md", text)
        return SeatStore(self.tmp / "core", self.tmp / "overlay")

    def test_bodies_join_parent_first(self):
        store = self.store(
            {
                "a": seat("model: m", "\n\nA\n\n"),
                "b": seat("extends: a", ""),
                "c": seat("extends: b", "C"),
            }
        )
        resolved = store.resolve("c")
        self.assertEqual(resolved.body, "A\n\nC")
        self.assertEqual(resolved.chain, ["a", "b", "c"])

    def test_child_replaces_and_silence_inherits(self):
        parent = (
            "name: p\ndescription: pd\nruntime: codex\nmodel: pm\n"
            "tools:\n  builtin: [read, bash]\n  mcp: [m.*]\ndisallowed:\n  builtin: [write]"
        )
        child = (
            "extends: p\nname: c\nruntime: gemini\nmodel: cm\n"
            "tools:\n  builtin: [grep]\ndisallowed:\n  mcp: [m.x]"
        )
        store = self.store({"p": seat(parent), "c": seat(child), "quiet": seat("extends: p")})
        keys = store.resolve("c").keys
        self.assertEqual((keys["name"], keys["runtime"], keys["model"]), ("c", "gemini", "cm"))
        self.assertEqual(keys["description"], "pd")
        # Replaced outright: the parent's bash and m.* are gone.
        self.assertEqual(keys["tools"], {"builtin": ["grep"], "mcp": []})
        self.assertEqual(keys["disallowed"], {"builtin": [], "mcp": ["m.x"]})
        quiet = store.resolve("quiet").keys
        self.assertEqual((quiet["name"], quiet["runtime"], quiet["model"]), ("p", "codex", "pm"))
        self.assertEqual(quiet["tools"], {"builtin": ["read", "bash"], "mcp": ["m.*"]})

    def test_hooks_fold_per_key_and_empty_opts_out(self):
        store = self.store(
            {
                "a": seat("hooks:\n  pre_work: /pre\n  post_work: /post\n  timeout_secs: 5"),
                "b": seat('extends: a\nhooks:\n  pre_work: ""'),
                "c": seat("extends: b\nhooks:\n  timeout_secs: 9"),
            }
        )
        self.assertEqual(
            store.resolve("c").keys["hooks"],
            {"pre_work": "", "post_work": "/post", "timeout_secs": "9"},
        )
        # Folding a child must not have edited the parent.
        self.assertEqual(store.resolve("a").keys["hooks"]["pre_work"], "/pre")
        self.assertNotIn("hooks", self.store({"d": seat("model: m")}).resolve("d").keys)

    def test_cycles_name_the_chain(self):
        store = self.store(
            {"a": seat("extends: b"), "b": seat("extends: c"), "c": seat("extends: b"), "s": seat("extends: s")}
        )
        with self.assertRaisesRegex(ShiftsError, "circular extends: a -> b -> c -> b"):
            store.resolve("a")
        with self.assertRaisesRegex(ShiftsError, "circular extends: s -> s"):
            store.resolve("s")

    def test_unknown_names(self):
        store = self.store({"a": seat("extends: gone"), "b": seat("extends: ../a")})
        with self.assertRaisesRegex(ShiftsError, "unknown agent `nope` - available: a, b"):
            store.resolve("nope")
        with self.assertRaisesRegex(ShiftsError, r"unknown agent `gone` \(extended by `a`\)"):
            store.resolve("a")
        with self.assertRaisesRegex(ShiftsError, "invalid name '../a'"):
            store.resolve("b")

    def test_overlay_wins_and_short_names_fall_back(self):
        core = {"core-x": seat("model: m", "core x"), "core-y": seat("extends: core-x", "core y")}
        self.assertEqual(self.store(core).resolve("x").body, "core x")

        store = self.store(core, {"x": seat("extends: core-x", "mine")})
        self.assertEqual(store.resolve("x").body, "core x\n\nmine")
        # The leaf extends core-x, so it reaches the core seat built on core-x too.
        self.assertEqual(store.resolve("y").body, "core x\n\nmine\n\ncore y")

        # An overlay file with a core name replaces it for every child.
        (self.tmp / "overlay/x.md").unlink()
        store = self.store(core, {"core-x": seat("model: n", "replaced")})
        self.assertEqual(store.resolve("y").body, "replaced\n\ncore y")

    def test_reviewer_overlay_reaches_reviewer_deep(self):
        overlay = {"reviewer": seat("extends: core-reviewer\nname: house\nmodel: sonnet", "House rule.")}
        for name, text in overlay.items():
            self.write(f"overlay/{name}.md", text)
        store = SeatStore(ROOT / "core/agents", self.tmp / "overlay")
        chain = ["core-reviewer", "reviewer", "core-reviewer-deep"]
        for name in ("reviewer-deep", "core-reviewer-deep"):
            deep = store.resolve(name)
            self.assertEqual(deep.chain, chain)
            self.assertLess(deep.body.index("House rule."), deep.body.index("# Deep Review"))
            self.assertEqual(deep.keys["model"], "sonnet")
            # Two seats with one name could not both be emitted.
            self.assertNotIn("name", deep.keys)
        self.assertEqual(store.resolve("reviewer").chain, chain[:2])
        self.assertEqual(store.resolve("reviewer").keys["name"], "house")

        self.write("overlay/reviewer-deep.md", seat("extends: core-reviewer-deep", "Mine."))
        self.assertEqual(store.resolve("reviewer-deep").chain, [*chain, "reviewer-deep"])

    def test_overlay_leaves_that_do_not_lead_back_are_not_inherited(self):
        core = {"core-x": seat("model: m", "x"), "core-y": seat("extends: core-x", "y")}
        cases = {
            "a replacement": {"x": seat("model: n", "other")},
            "a leaf built on the child": {"x": seat("extends: core-y", "other")},
            "a broken chain": {"x": seat("extends: gone", "other")},
        }
        for name, overlay in cases.items():
            with self.subTest(name):
                self.assertEqual(self.store(core, overlay).resolve("y").chain, ["core-x", "core-y"])

    def test_overlay_leaves_of_base_seats_stay_leaves(self):
        core = {"core-default": seat("model: m", "base"), "core-y": seat("extends: core-default", "y")}
        store = self.store(core, {"default": seat("extends: core-default\nmodel: n", "mine")})
        self.assertEqual(store.resolve("y").chain, ["core-default", "core-y"])
        self.assertEqual(store.resolve("default").body, "base\n\nmine")

    def test_parents_do_not_use_the_short_name_fallback(self):
        store = self.store({"core-x": seat("model: m"), "a": seat("extends: x")})
        with self.assertRaisesRegex(ShiftsError, "unknown agent `x`"):
            store.resolve("a")

    def test_missing_directory_and_unreadable_file(self):
        with self.assertRaisesRegex(ShiftsError, "agent directory not found"):
            SeatStore(self.tmp / "nowhere")
        store = self.store({"ok": seat("model: m")})
        (self.tmp / "core/bad.md").write_bytes(b"\xff\xfe")
        with self.assertRaisesRegex(ShiftsError, "cannot read .*bad.md"):
            store.resolve("bad")


class Names(unittest.TestCase):
    def test_validate_name(self):
        for good in ("a", "core-reviewer", "AGENTS.md", "a_b.c"):
            self.assertEqual(validate_name(good), good)
        for bad in ("", ".", "..", ".hidden", "a..b", "a/b", "/etc/passwd", "../a", "a\\b", "a b", "a\n", "a\0"):
            with self.subTest(bad), self.assertRaises(ShiftsError):
                validate_name(bad)


class ClaudeTools(unittest.TestCase):
    def test_maps_every_builtin_and_mcp_shape(self):
        spec = {
            "builtin": ["read", "write", "edit", "bash", "grep", "glob", "agent", "read"],
            "mcp": ["memory.search_all", "my-files.*"],
        }
        self.assertEqual(
            claude_tools(spec),
            ["Read", "Write", "Edit", "Bash", "Grep", "Glob", "Agent", "SendMessage"]
            + ["mcp__memory__search_all", "mcp__my-files__*"],
        )

    def test_unmappable_tools_are_errors(self):
        with self.assertRaisesRegex(ShiftsError, "unknown builtin tool `reed`"):
            claude_tools({"builtin": ["reed"], "mcp": []})
        for entry in ("memory", "memory.", ".x", "*", "a.b.c", "a.b*"):
            with self.subTest(entry), self.assertRaisesRegex(ShiftsError, "malformed mcp tool"):
                claude_tools({"builtin": [], "mcp": [entry]})


if __name__ == "__main__":
    unittest.main()
