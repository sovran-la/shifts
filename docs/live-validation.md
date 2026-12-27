# shifts — Live Validation Suite (`shifts_testing_*`)

Offline unit and E2E tests (`./scripts/run_e2e.sh`) verify deterministic runner logic, packaging, overlays, `docs/todo/` handling, and security edge cases without network calls. This document defines the **live validation repos** used to prove real LLM judgment, spec-backed `/dayshift:init`, real GitHub GraphQL/PR/label APIs, real GitHub Actions CI, both Nightshift trackers (`todo` and `issues`), and acceptable wall-clock latency across four distinct repository shapes.

All four repos live as private repositories under `sovran-la/shifts_testing_<type>` and carry a `baseline` tag so they can be reset and re-run cleanly after future prompt or runner changes.

## Global Invariants (Required Across Every Run)

Every test run across all four repos must satisfy:

- **Zero auto-merges:** no PR is merged by `dayshift` or `nightshift`.
- **Clean lifecycle:** no stranded `<checkout>.nightshift/run.lock` (stale locks from dead local PIDs are reclaimed and noted in `report.md`; live or foreign-host locks refuse cleanly) and no orphaned clean worktrees after exit; created branches remain intact.
- **No AI attribution:** zero AI co-author trailers, footers, or session links in commits, PR bodies, or issue comments.
- **Clean-context review & push ban:** Nightshift never trusts builder self-reported review status — Python launches a separate clean-context reviewer subprocess after the Verifier passes (and reviews any `fix-ci` commit before `gh pr ready`), while blocking worker subprocesses from running `git push` via `remote.origin.pushurl`.
- **Living-spec hygiene:** `docs/specs/` stays present-tense caller-visible behavior; confirmed or undecided bugs stay out of specs and live in `docs/todo/`; resolved bug todos are deleted and covered `-untested.md` items are removed (file deleted when empty).
- **Fast Reviewer discipline:** fast rounds produce no `docs/reviews/` monograph and stay silent on anything enforced by the repo's Verifier command or CI.
- **Public-safe hygiene:** no local machine paths or secrets appear in pushed commits, PR descriptions, or issue comments.
- **Ratchet rule:** any bug caught during live validation becomes an offline regression test in `tests/e2e/` before marking validation complete.

---

## 1. `shifts_testing_greenfield` — Zero Tests, Zero CI (Greenfield Fast Spec Path & Preflight Refusal)

**Repo shape:** Minimal working Python script (`app.py`, ~80 lines) + `README.md`. No test suite, no linter config, no `.github/workflows/`, no `docs/specs/`.

**Seeded items:**
1. **GitHub Issue (labeled `nightshift`):** Clear, bounded bug fix (e.g., empty input raises `ZeroDivisionError` instead of returning `0`).
2. **Bug todo (added after tests exist):** Clear `docs/todo/<area>-<slug>.md` with `Callers could depend on the current behavior: No`.

**Validation sequence:**
1. Run `/dayshift:init` on a clean checkout.
2. **Before adding any test runner or verifier**, run `nightshift --max 1`.
3. Run `/dayshift:build --fast` for a small feature addition, then add a minimal `unittest` suite + single-line `## Verifier` in `AGENTS.md`, and run `/dayshift:review` on the branch.
4. Run `nightshift --tracker todo --max 1` against the seeded `docs/todo/` bug item, then run `nightshift --tracker issues --max 1` against the seeded GitHub Issue.

**Exit criteria:** *(Verified live clean-room `--isolated`, 2026-12-26)*
- [x] `/dayshift:init` initializes without blocking despite having no tests; cuts `dayshift/adopt-shifts` and opens `"Adopt shifts"` PR with `docs/specs/SPEC.md`, `docs/specs/<area>.md`, `AGENTS.md` (no `## Verifier` code block yet), `CLAUDE.md` (`@AGENTS.md`), and `REVIEW.md`.
- [x] `nightshift --max 1` **before adding tests/verifier** refuses cleanly during preflight (non-zero exit naming the missing `## Verifier` command, zero branches/PRs, no stranded `run.lock`).
- [x] `/dayshift:build --fast` builds and commits without spawning a paired reviewer or updating specs/plans, and explicitly reminds the user on finish that specs, plans, and review were skipped.
- [x] `/dayshift:review` runs in clean context, stays under ~5 minutes (30s), writes no report file, and reports only concrete-trigger findings (or clean pass).
- [x] Both `nightshift --tracker todo --max 1` and `nightshift --tracker issues --max 1` fix their respective items, detect **no CI** without hanging, mark each PR ready, delete the resolved todo / swap `nightshift` -> `nightshift-pr`, write `report.md`, and release `run.lock`.

---

## 2. `shifts_testing_rust` — Systems, Concurrency, Specs, `docs/todo/` & Full PR CI (Nightshift Workhorse)

**Repo shape:** Small multi-module Rust crate (~250 lines) with three distinct areas (`src/storage.rs`, `src/limiter.rs`, `src/api.rs`), a single Verifier command (`cargo fmt --check && cargo clippy -- -D warnings && cargo test`), and `.github/workflows/ci.yml` running on every PR.

**Seeded work:**
- **Seeded `docs/todo/` items (for `--tracker todo`):**
  1. **Clear — `storage` (`docs/todo/storage-ttl.md`):** deterministic TTL eviction bug with `Callers could depend: No`.
  2. **Clear — `api` (`docs/todo/api-untested.md`):** untested spec statement(s) for test-only coverage.
  3. **Clear — `storage` (`docs/todo/storage-empty.md`):** second clear bug in `storage` to test one-unit-per-area deferral (`Deferred (area busy)`).
  4. **Ambiguous / breaking (`docs/todo/storage-weights.md`):** `What was intended: Undecided` or `Callers could depend on the current behavior: Yes`.
- **Seeded GitHub Issues (labeled `nightshift`, for `--tracker issues`):**
  1. **Clear — `storage`:** deterministic bug in TTL eviction with concrete expected behavior.
  2. **Clear — `api`:** deterministic input-validation bug returning 500 instead of 400 on negative limit.
  3. **Clear — `storage` (same area as #1):** second clear bug in `storage` to test one-unit-per-area deferral (`Deferred (area busy)`).
  4. **Ambiguous / breaking:** *"Change default cache eviction policy and return type to support weights"* (leaves eviction algorithm, weight units, and public API break undecided).

**Validation sequence:**
1. Run `/dayshift:init` (existing-codebase 3-checkpoint flow).
2. Run `/dayshift:plan` -> `/dayshift:build` on a concurrency fix in `src/limiter.rs` (lock held across simulated slow work or read-modify-write race).
3. Run `nightshift --tracker todo --limit 2 --max 4` against the seeded `docs/todo/` queue (**Todo Run**).
4. Run `nightshift --tracker issues --limit 2 --max 4` against the 4 seeded GitHub Issues (**Issues Run #1**).
5. Close one ready issue PR **unmerged** (leave its `nightshift-pr` label intact), then run `nightshift --tracker issues --limit 2 --max 4` again (**Issues Run #2**).

**Exit criteria:** *(Verified live clean-room `--isolated`, 2026-12-26)*
- [x] `/dayshift:init` discovers the single Rust Verifier, agrees on areas (`storage`, `limiter`, `api`) at Checkpoint 1, runs parallel `reader` subagents, keeps suspected bugs out of `docs/specs/` into `docs/todo/` at Checkpoint 2, writes `docs/plans/YYYY-MM-DD-adopt-shifts.md`, and confirms `REVIEW.md` rules.
- [x] Concurrency fix in `src/limiter.rs` lands in clean commit order (plan -> spec diff -> code + tests), triggers automatic **deep** review escalation without `--deep`, and uses controlled coordination (no `sleep()` proof).
- [x] **Todo Run:** `storage-ttl.md` writes plan + spec update + code/test and deletes the todo; `api-untested.md` runs in parallel and trims/deletes covered items (`- Covers:` in PR body); `storage-empty.md` is **deferred** (`Deferred (area busy)`) rather than running on the same `base_sha`; ambiguous `storage-weights.md` creates zero branches/PRs, leaves the file untouched, records its SHA-256 in `todo_state.json` (so an unchanged re-run skips it with zero LLM calls until edited), and lists the exact open decision in `report.md`; each built PR passes a separate clean-context reviewer subprocess before `gh pr ready`.
- [x] **Issues Run #1:** issues #1 (`storage`) and #2 (`api`) build in parallel using spec areas; issue #3 (`storage`) is **deferred** (`Deferred (area busy)`) rather than colliding on the same `base_sha`; issue #4 posts exact open decisions and swaps `nightshift` -> `needs-decision`; any stuck issue (no PR opened) swaps `nightshift` -> `nightshift-stuck` so it is not retried automatically; each fix PR passes a separate clean-context reviewer subprocess and waits for real GitHub Actions checks on the exact pushed SHA (with any `fix-ci` commit also passing separate clean-context review, or remaining a draft if Blocking findings come back) before `gh pr ready`.
- [x] **Issues Run #2:** exits 0 with existing `needs-decision`/`nightshift-pr`/`nightshift-stuck` labels, never rebuilds the closed-unmerged PR, and rotates the prior report under its actual run ID.

---

## 3. `shifts_testing_node_api` — TypeScript/Node API, Pre-Existing `AGENTS.md`, Specs & Security Review

**Repo shape:** Minimal TypeScript/Node HTTP API (~200 lines) using `node:test` and `tsc --noEmit`, a PR CI workflow, a pre-existing `AGENTS.md` containing repo-specific conventions, and two seeded subtle bugs (unconditional `X-Forwarded-For` trust and unvalidated filename path join).

**Validation sequence:**
1. Run `/dayshift:init` (confirming preservation of pre-existing `AGENTS.md` rules + spec generation + suspected bugs into `docs/todo/`).
2. Run `/dayshift:build add rate limiting to POST /upload` (intentionally vague raw prompt).
3. Start a **fresh session** and run `/dayshift:review` on the resulting branch/PR.
4. Run `/dayshift:review` against a branch introducing the path-traversal bug.
5. Run `nightshift --tracker auto --max 1` with zero open `nightshift` GitHub issues and one clear `docs/todo/` bug file.

**Exit criteria:** *(Verified live clean-room `--isolated`, 2026-12-26)*
- [x] `/dayshift:init` merges cleanly without clobbering pre-existing `AGENTS.md` conventions, records `npm run typecheck && npm test` (with fresh-worktree `node_modules` bootstrap guidance backfilled in `init.md`) as `## Verifier`, writes `docs/specs/` + `docs/plans/YYYY-MM-DD-adopt-shifts.md`, and places the seeded bugs in `docs/todo/` (not `docs/specs/`).
- [x] `/dayshift:build` **stops before writing code**, asks tight clarifying questions, writes a settled plan in `docs/plans/`, updates the touched area spec, pairs a reviewer (finishing within ~10 minutes total, zero `docs/reviews/` files), and records `Contract: docs/plans/...`.
- [x] Fresh-session `/dayshift:review` finds `docs/plans/`, `docs/specs/`, and `docs/todo/` without the original chat transcript and catches the path-traversal bug as **Blocking** with concrete failing input, reachable route, and impact (zero lint/type/style nits).
- [x] `nightshift --tracker auto --max 1` automatically selects the `todo` tracker when no `nightshift` GitHub issues are open, builds the clear todo PR, passes real CI, and marks it ready.

---

## 4. `shifts_testing_monorepo` — Multi-Package, Spec Areas, Linked Worktree & Path-Filtered CI

**Repo shape:** Two small packages — `packages/core` (Python) and `packages/cli` (Python) — with **path-filtered GitHub Actions** (`.github/workflows/core-ci.yml` triggers only on `packages/core/**`; `.github/workflows/cli-ci.yml` triggers only on `packages/cli/**`), plus a root Verifier running both suites.

**Seeded work:**
- **GitHub Issues (labeled `nightshift`):** one clear bug strictly inside `packages/core` and one strictly inside `packages/cli`.
- **`docs/todo/` items:** one clear bug in `docs/todo/core-<slug>.md` and one in `docs/todo/cli-<slug>.md`.

**Validation sequence:**
1. Run `/dayshift:init` to generate multi-package living specs (`docs/specs/SPEC.md`, `docs/specs/core.md`, `docs/specs/cli.md`) and root Verifier.
2. Run `/dayshift:plan` on a cross-package feature spanning `packages/core` and `packages/cli`.
3. Create a **linked git worktree** (`git worktree add ../monorepo-wt main`) and launch **both** `nightshift --tracker todo --limit 2 --max 2` and `nightshift --tracker issues --limit 2 --max 2` **from inside the linked worktree**.

**Exit criteria:** *(Verified live clean-room `--isolated`, 2026-12-26)*
- [x] `/dayshift:init` maps `core` and `cli` areas via parallel `reader` subagents and passes all spec/todo cross-checks.
- [x] `/dayshift:plan` reads `docs/specs/` and `docs/todo/` across both packages, iterates until `Open questions: None.`, and writes `docs/plans/YYYY-MM-DD-<slug>.md` without editing source code.
- [x] Both `nightshift` runs from the linked worktree resolve `<main-checkout>.nightshift/` cleanly (never creating a duplicate state dir beside the linked worktree), run `core` and `cli` in parallel by spec area, wait for each path-filtered Actions workflow on the exact pushed SHA without hanging on the sibling workflow, clean up worktrees, keep branches, and report ready PRs.

---

## Resetting & Running Sign-Off

1. Before a validation pass, reset each test repo to its `baseline` tag (close open test PRs, delete `nightshift/*` remote branches, reset issue labels to `nightshift`, remove `<checkout>.nightshift/`).
2. Run offline + live checks in `shifts` first:
   ```sh
   python3 -m unittest discover -s tests
   ./scripts/run_e2e.sh --live
   ```
3. Execute Scenarios 1–4 above and record pass/fail + wall-clock times.
4. Release sign-off requires **every exit criterion above checked**, zero global invariant violations, and any newly discovered bugs backfilled into `tests/e2e/`.
