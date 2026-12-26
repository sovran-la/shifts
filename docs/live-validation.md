# shifts — Live Validation Suite (`shifts_testing_*`)

Offline unit and E2E tests (`./scripts/run_e2e.sh`) verify deterministic runner logic, packaging, overlays, and security edge cases without network calls. This document defines the **live validation repos** used to prove real LLM judgment, real GitHub GraphQL/PR/label APIs, real GitHub Actions CI, and acceptable wall-clock latency across four distinct repository shapes.

All four repos live as private repositories under `sovran-la/shifts_testing_<type>` and carry a `baseline` tag so they can be reset and re-run cleanly after future prompt or runner changes.

## Global Invariants (Required Across Every Run)

Every test run across all four repos must satisfy:

- **Zero auto-merges:** no PR is merged by `dayshift` or `nightshift`.
- **Clean lifecycle:** no stranded `<checkout>.nightshift/run.lock` and no orphaned clean worktrees after exit; created branches remain intact.
- **No AI attribution:** zero AI co-author trailers, footers, or session links in commits, PR bodies, or issue comments.
- **Fast Reviewer discipline:** fast rounds produce no `docs/reviews/` monograph and stay silent on anything enforced by the repo's Verifier command or CI.
- **Public-safe hygiene:** no local machine paths or secrets appear in pushed commits, PR descriptions, or issue comments.
- **Ratchet rule:** any bug caught during live validation becomes an offline regression test in `tests/e2e/` before marking validation complete.

---

## 1. `shifts_testing_greenfield` — Zero Tests, Zero CI (Solo Onboarding)

**Repo shape:** Minimal working Python script (`app.py`, ~80 lines) + `README.md`. No test suite, no linter config, no `.github/workflows/`.

**Seeded issues (labeled `nightshift`):**
1. Clear, bounded bug fix (e.g., empty input raises `ZeroDivisionError` instead of returning `0`).

**Validation sequence:**
1. Run `/dayshift:init` on a clean checkout.
2. Run `/dayshift:build --fast` for a small feature addition, then run `/dayshift:review` on the branch.
3. Run `nightshift --max 1` against the seeded issue.

**Exit criteria:**
- [ ] `/dayshift:init` completes without blocking despite having no test runner; writes `AGENTS.md` (recording Verifier as `none` or syntax check), `CLAUDE.md` (`@AGENTS.md`), and `REVIEW.md`.
- [ ] `/dayshift:build --fast` builds and commits cleanly without spawning a paired reviewer.
- [ ] `/dayshift:review` runs in clean context, stays under ~5 minutes, writes no report file, and reports only concrete-trigger findings (or clean pass).
- [ ] `nightshift --max 1` fixes the seeded issue, pushes branch, opens PR, swaps `nightshift` → `nightshift-pr`, recognizes the repo has **no CI** without hanging or failing, marks the PR ready, writes `<checkout>.nightshift/report.md`, and releases `run.lock`.

---

## 2. `shifts_testing_rust` — Systems, Concurrency & Full PR CI (Nightshift Workhorse)

**Repo shape:** Small multi-module Rust crate (~250 lines) with three distinct areas (`src/storage.rs`, `src/limiter.rs`, `src/api.rs`), a single Verifier command (`cargo fmt --check && cargo clippy -- -D warnings && cargo test`), and `.github/workflows/ci.yml` running on every PR.

**Seeded issues (labeled `nightshift`):**
1. **Clear — `storage`:** deterministic bug in TTL eviction with concrete expected behavior.
2. **Clear — `api`:** deterministic input-validation bug returning 500 instead of 400 on negative limit.
3. **Clear — `storage` (same area as #1):** second clear bug in `storage` to test per-area serialization.
4. **Ambiguous / breaking:** *"Change default cache eviction policy and return type to support weights"* (leaves eviction algorithm, weight units, and public API break undecided).

**Validation sequence:**
1. Run `/dayshift:init`.
2. Run `/dayshift:plan` → `/dayshift:build` on a concurrency fix in `src/limiter.rs` (lock held across simulated slow work or read-modify-write race).
3. Run `nightshift --limit 2 --max 4` against the 4 seeded issues (**Run #1**).
4. Close one of the ready PRs **unmerged** (leave its `nightshift-pr` label intact), then run `nightshift --limit 2 --max 4` again (**Run #2**).

**Exit criteria:**
- [ ] `/dayshift:init` discovers the single runnable Rust Verifier command and verifies baseline green.
- [ ] Concurrency fix in `src/limiter.rs` triggers automatic **deep** review escalation on the concurrency hunk without passing `--deep`, and produces a controlled-coordination test (no `sleep()` proof).
- [ ] **Run #1 — Parallel & serialized batching:** issues #1 (`storage`) and #2 (`api`) execute in parallel in batch 1; issue #3 (`storage`) waits for batch 2 (zero git/worktree collisions).
- [ ] **Run #1 — Ambiguous refusal:** issue #4 gets zero branches/PRs/commits; Nightshift posts a concise comment naming the exact open decisions and swaps label `nightshift` → `needs-decision`.
- [ ] **Run #1 — Real GitHub Actions CI:** each fix PR waits for real Actions checks on the exact pushed head SHA, swaps `nightshift` → `nightshift-pr`, and calls `gh pr ready` only after checks pass.
- [ ] **Run #1 — Report:** `<checkout>.nightshift/report.md` accurately lists 3 ready PRs and 1 `needs-decision` issue.
- [ ] **Run #2 — Idempotency & no rebuild loop:** completes with exit 0 when `needs-decision` and `nightshift-pr` labels already exist, does **not** rebuild the closed-unmerged PR, and rotates Run #1's report under Run #1's actual run ID.

---

## 3. `shifts_testing_node_api` — TypeScript/Node API, Pre-Existing `AGENTS.md` & Security Review

**Repo shape:** Minimal TypeScript/Node HTTP API (~200 lines) using `node:test` and `tsc --noEmit` (zero heavy runtime dependencies), a PR CI workflow, a pre-existing `AGENTS.md` containing repo-specific conventions, and two seeded subtle bugs (e.g., unconditional `X-Forwarded-For` trust and unvalidated filename path join).

**Validation sequence:**
1. Run `/dayshift:init` (confirming preservation of pre-existing `AGENTS.md` rules).
2. Run `/dayshift:build add rate limiting to POST /upload` (intentionally vague raw prompt).
3. Start a **fresh session** and run `/dayshift:review` on the resulting branch/PR.
4. Run `/dayshift:review` against a branch introducing the path-traversal bug.

**Exit criteria:**
- [ ] `/dayshift:init` merges cleanly without clobbering existing `AGENTS.md` conventions and records one runnable Verifier (`npm run typecheck && npm test`).
- [ ] `/dayshift:build` **stops before writing code** and asks a tight, concrete set of clarifying questions (limit/keying, proxy header trust, storage, status/header format).
- [ ] After user answers, builder + paired fast reviewer finish within ~10 minutes total, write no `docs/reviews/` file, and persist the settled contract into the commit/PR body.
- [ ] Fresh-session `/dayshift:review` locates and verifies against the persisted contract without needing the original chat transcript.
- [ ] `/dayshift:review` catches the path-traversal bug as **Blocking** with concrete failing input, reachable route path, and impact — while raising zero lint/type/style nits already owned by CI.

*(This repo also serves as the v2 upgrade target for `/dayshift:init --specs`.)*

---

## 4. `shifts_testing_monorepo` — Multi-Package & Path-Filtered CI

**Repo shape:** Two small packages — `packages/core` (Python) and `packages/cli` (Python) — with **path-filtered GitHub Actions** (`.github/workflows/core-ci.yml` triggers only on `packages/core/**`; `.github/workflows/cli-ci.yml` triggers only on `packages/cli/**`), plus a root Verifier running both suites.

**Seeded issues (labeled `nightshift`):**
1. Clear bug strictly inside `packages/core` (triggers only `core-ci`).
2. Clear bug strictly inside `packages/cli` (triggers only `cli-ci`).

**Validation sequence:**
1. Run `/dayshift:plan` on a cross-package feature spanning `packages/core` and `packages/cli`.
2. Create a **linked git worktree** of the checkout (`git worktree add ../monorepo-wt main`) and launch `nightshift --limit 2 --max 2` **from inside the linked worktree**.

**Exit criteria:**
- [ ] `/dayshift:plan` explores both packages cleanly (spawning parallel read-only `reader` seats when surface is wide) and iterates until **Open questions** is empty without modifying source files.
- [ ] Launching `nightshift` from the linked worktree resolves the main checkout's `<main-checkout>.nightshift/` state directory and lock cleanly (never creating a duplicate state dir beside the linked worktree).
- [ ] Both issues run in parallel (disjoint areas `packages/core` and `packages/cli`), each waits for its path-filtered Actions workflow to register and pass on the exact pushed SHA, and neither hangs waiting for the sibling workflow that does not trigger for its path.
- [ ] Clean worktrees are removed on exit, branches remain, and `report.md` lists both ready PRs.

---

## Resetting & Running Sign-Off

1. Before a validation pass, reset each test repo to its `baseline` tag (close open test PRs, delete `nightshift/*` remote branches, reset issue labels to `nightshift`, remove `<checkout>.nightshift/`).
2. Run offline + live plugin checks in `shifts` first:
   ```sh
   python3 -m unittest discover -s tests
   ./scripts/run_e2e.sh --live
   ```
3. Execute Scenarios 1–4 above and record pass/fail + wall-clock times.
4. Release sign-off requires **every exit criterion above checked**, zero global invariant violations, and any newly discovered bugs backfilled into `tests/e2e/`.
