"""E2E tests for SHIFTS_OVERLAY_DIR, extends: resolution, hooks, and --emit claude."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

try:
    from e2e.harness import E2ECase, ROOT, clean_env, run_cmd
except ImportError:
    from harness import E2ECase, ROOT, clean_env, run_cmd

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shifts_lib.resolve import SeatStore  # noqa: E402

FETCH = ROOT / "bin" / "shifts-fetch"


def parse_emitted(path: Path) -> tuple[dict[str, str], str]:
    text = path.read_text(encoding="utf-8")
    _, header_block, body = text.split("---\n", 2)
    header = dict(line.split(": ", 1) for line in header_block.splitlines())
    return header, body


class OverlaysAndEmitE2E(E2ECase):
    """Exercise full CLI overlay resolution and Claude Code subagent emission."""

    def setUp(self) -> None:
        super().setUp()
        self.overlay = self.tmp / "overlays"
        self.overlay.mkdir()
        self.out = self.tmp / "emitted"

    def _env(self, **extra: str) -> dict[str, str]:
        return clean_env(SHIFTS_OVERLAY_DIR=str(self.overlay), **extra)

    def _write_overlay(self, filename: str, content: str) -> Path:
        path = self.overlay / filename
        path.write_text(content, encoding="utf-8")
        return path

    def test_overlay_chain_order_last_writer_wins_and_reviewer_deep_inheritance(self) -> None:
        self._write_overlay(
            "default.md",
            "---\nextends: core-default\nmodel: haiku\n---\nDEFAULT_OVERLAY_RULE\n",
        )
        self._write_overlay(
            "builder.md",
            "---\n"
            "extends: core-builder\n"
            "model: sonnet\n"
            "tools:\n"
            "  builtin: [read, edit, bash, agent]\n"
            "  mcp: [memory.search, files.*]\n"
            "disallowed:\n"
            "  mcp: [files.delete]\n"
            "hooks:\n"
            "  pre_work: /usr/local/bin/pre\n"
            "  post_work: /usr/local/bin/post\n"
            "  timeout_secs: 45\n"
            "---\n"
            "BUILDER_OVERLAY_RULE\n",
        )
        self._write_overlay(
            "reviewer.md",
            "---\n"
            "extends: core-reviewer\n"
            "name: house-reviewer\n"
            "model: sonnet\n"
            "---\n"
            "REVIEWER_OVERLAY_RULE\n",
        )
        self._write_overlay(
            "codex-worker.md",
            "---\n"
            "extends: core-coding\n"
            "runtime: codex\n"
            "description: External runtime seat\n"
            "tools:\n"
            "  builtin: [read, bash]\n"
            "---\n"
            "CODEX_SEAT_BODY\n",
        )

        env = self._env()

        # Parent-first body order for builder: core-default -> core-coding -> core-builder -> builder.
        builder_res = run_cmd(FETCH, "agent", "builder", cwd=self.tmp, env=env)
        self.assertEqual(builder_res.returncode, 0, builder_res.stderr)
        body = builder_res.stdout
        self.assertLess(body.index("# Working Unattended"), body.index("# Writing Code"))
        self.assertLess(body.index("# Writing Code"), body.index("# Builder"))
        self.assertLess(body.index("# Builder"), body.index("BUILDER_OVERLAY_RULE"))
        # default.md is a base-seat leaf, so it must NOT leak into builder.
        self.assertNotIn("DEFAULT_OVERLAY_RULE", body)

        # default.md still resolves as its own seat with parent-first order.
        default_res = run_cmd(FETCH, "agent", "default", cwd=self.tmp, env=env)
        self.assertEqual(default_res.returncode, 0, default_res.stderr)
        self.assertLess(default_res.stdout.index("# Working Unattended"), default_res.stdout.index("DEFAULT_OVERLAY_RULE"))

        # reviewer overlay reaches reviewer-deep in parent-first order.
        deep_res = run_cmd(FETCH, "agent", "reviewer-deep", cwd=self.tmp, env=env)
        self.assertEqual(deep_res.returncode, 0, deep_res.stderr)
        self.assertLess(deep_res.stdout.index("# Reviewer"), deep_res.stdout.index("REVIEWER_OVERLAY_RULE"))
        self.assertLess(deep_res.stdout.index("REVIEWER_OVERLAY_RULE"), deep_res.stdout.index("# Deep Review"))

        # --emit claude verifies tool mapping, last-writer-wins, runtime skipping, and reviewer-deep name safety.
        emit_res = run_cmd(FETCH, "--emit", "claude", "--out", self.out, cwd=self.tmp, env=env)
        self.assertEqual(emit_res.returncode, 0, emit_res.stderr)
        self.assertIn("skipped codex-worker: runtime is codex", emit_res.stderr)
        emitted_names = sorted(p.name for p in self.out.iterdir())
        self.assertEqual(
            emitted_names,
            ["builder.md", "default.md", "reader.md", "reviewer-deep.md", "reviewer.md"],
        )

        # Last-writer-wins on tools & model + agent/mcp mapping.
        b_hdr, b_body = parse_emitted(self.out / "builder.md")
        self.assertEqual(b_hdr["name"], "builder")
        self.assertEqual(b_hdr["model"], '"sonnet"')
        self.assertEqual(
            b_hdr["tools"],
            "Read, Edit, Bash, Agent, SendMessage, mcp__memory__search, mcp__files__*",
        )
        self.assertEqual(b_hdr["disallowedTools"], "mcp__files__delete")
        # Parent's `write`, `grep`, `glob` must NOT leak after child replaced `tools:`.
        for replaced_out in ("Write", "Grep", "Glob"):
            self.assertNotIn(replaced_out, b_hdr["tools"])
        self.assertIn("BUILDER_OVERLAY_RULE", b_body)

        # reviewer.md's name applies only to reviewer, while its model & body reach reviewer-deep.
        r_hdr, _ = parse_emitted(self.out / "reviewer.md")
        d_hdr, d_body = parse_emitted(self.out / "reviewer-deep.md")
        self.assertEqual(r_hdr["name"], "house-reviewer")
        self.assertEqual(d_hdr["name"], "reviewer-deep")
        self.assertEqual(d_hdr["model"], '"sonnet"')
        self.assertIn("REVIEWER_OVERLAY_RULE", d_body)

    def test_hooks_fold_per_key_with_empty_string_opt_out(self) -> None:
        self._write_overlay(
            "base-hooked.md",
            "---\n"
            "extends: core-default\n"
            "runtime: claude-code\n"
            "hooks:\n"
            "  pre_work: /hooks/pre\n"
            "  post_work: /hooks/post\n"
            "  timeout_secs: 60\n"
            "---\n"
            "BASE_HOOKED\n",
        )
        self._write_overlay(
            "mid-hooked.md",
            '---\nextends: base-hooked\nhooks:\n  pre_work: ""\n---\nMID_HOOKED\n',
        )
        self._write_overlay(
            "leaf-hooked.md",
            "---\n"
            "extends: mid-hooked\n"
            "description: Hooked leaf seat\n"
            "hooks:\n"
            "  timeout_secs: 15\n"
            "---\n"
            "LEAF_HOOKED\n",
        )

        store = SeatStore(ROOT / "core/agents", self.overlay)
        leaf = store.resolve("leaf-hooked")
        self.assertEqual(
            leaf.keys["hooks"],
            {"pre_work": "", "post_work": "/hooks/post", "timeout_secs": "15"},
        )
        # Folding child must not mutate parent's hooks.
        self.assertEqual(store.resolve("base-hooked").keys["hooks"]["pre_work"], "/hooks/pre")

        # CLI rendering and --emit claude accept seats with folded hooks without executing them.
        env = self._env()
        agent_out = run_cmd(FETCH, "agent", "leaf-hooked", cwd=self.tmp, env=env)
        self.assertEqual(agent_out.returncode, 0, agent_out.stderr)
        self.assertLess(agent_out.stdout.index("BASE_HOOKED"), agent_out.stdout.index("MID_HOOKED"))
        self.assertLess(agent_out.stdout.index("MID_HOOKED"), agent_out.stdout.index("LEAF_HOOKED"))

        emit_res = run_cmd(FETCH, "--emit", "claude", "--out", self.out, cwd=self.tmp, env=env)
        self.assertEqual(emit_res.returncode, 0, emit_res.stderr)
        self.assertTrue((self.out / "leaf-hooked.md").is_file())

    def test_bom_leading_blanks_and_crlf_frontmatter_resilience(self) -> None:
        raw = (
            "\ufeff\r\n\r\n---\r\n"
            "extends: core-reviewer\r\n"
            "model: sonnet\r\n"
            "---\r\n"
            "BOM_OVERLAY_BODY\r\n"
        )
        (self.overlay / "reviewer.md").write_bytes(raw.encode("utf-8"))

        env = self._env()
        fetched = run_cmd(FETCH, "agent", "reviewer", cwd=self.tmp, env=env)
        self.assertEqual(fetched.returncode, 0, fetched.stderr)
        self.assertIn("# Reviewer", fetched.stdout)
        self.assertIn("BOM_OVERLAY_BODY", fetched.stdout)
        self.assertNotIn("extends: core-reviewer", fetched.stdout)

        emitted = run_cmd(FETCH, "--emit", "claude", "--out", self.out, cwd=self.tmp, env=env)
        self.assertEqual(emitted.returncode, 0, emitted.stderr)
        hdr, body = parse_emitted(self.out / "reviewer.md")
        self.assertEqual(hdr["model"], '"sonnet"')
        self.assertIn("BOM_OVERLAY_BODY", body)

    def test_emit_refuses_symlinks_and_non_generated_files(self) -> None:
        env = self._env()
        self.out.mkdir(parents=True)

        # 1) Dangling symlink must be refused and target outside --out must not be created.
        outside = self.tmp / "outside"
        outside.mkdir()
        dangling_target = outside / "escaped.md"
        (self.out / "reviewer.md").symlink_to(dangling_target)
        res = run_cmd(FETCH, "--emit", "claude", "--out", self.out, cwd=self.tmp, env=env)
        self.assertEqual(res.returncode, 1)
        self.assertIn("symbolic link", res.stderr)
        self.assertFalse(dangling_target.exists())
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["reviewer.md"])
        (self.out / "reviewer.md").unlink()

        # 2) Live symlink (even pointing to a generated-looking file) must be refused and untouched.
        live_target = outside / "live.md"
        live_target.write_text("<!-- shifts old -->\nkeep me\n", encoding="utf-8")
        (self.out / "builder.md").symlink_to(live_target)
        res = run_cmd(FETCH, "--emit", "claude", "--out", self.out, cwd=self.tmp, env=env)
        self.assertEqual(res.returncode, 1)
        self.assertIn("symbolic link", res.stderr)
        self.assertEqual(live_target.read_text(encoding="utf-8"), "<!-- shifts old -->\nkeep me\n")
        (self.out / "builder.md").unlink()

        # 3) Non-generated file must be refused without partial writes.
        hand = self.out / "reader.md"
        hand.write_text("# Hand-written agent\nDo not clobber.\n", encoding="utf-8")
        res = run_cmd(FETCH, "--emit", "claude", "--out", self.out, cwd=self.tmp, env=env)
        self.assertEqual(res.returncode, 1)
        self.assertIn("refusing to overwrite", res.stderr)
        self.assertEqual(hand.read_text(encoding="utf-8"), "# Hand-written agent\nDo not clobber.\n")
        self.assertFalse((self.out / "builder.md").exists())

        # 4) Once hand-written file is removed, emit succeeds and subsequent re-emit updates cleanly.
        hand.unlink()
        ok1 = run_cmd(FETCH, "--emit", "claude", "--out", self.out, cwd=self.tmp, env=env)
        self.assertEqual(ok1.returncode, 0, ok1.stderr)
        (self.out / "reader.md").write_text("<!-- shifts 0.0.0 stale -->\n", encoding="utf-8")
        ok2 = run_cmd(FETCH, "--emit", "claude", "--out", self.out, cwd=self.tmp, env=env)
        self.assertEqual(ok2.returncode, 0, ok2.stderr)
        self.assertIn("# Reader", (self.out / "reader.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
