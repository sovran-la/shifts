"""One nightshift run, from the lock to the report.

Python owns everything with one right answer: the lock, worktrees, batches,
labels, pushes, PRs, CI, and the report. Agents own judgment: whether an item is
settled, and how to build and review it.
"""

from __future__ import annotations

import shutil
import signal
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from shifts_lib import ShiftsError, nightshift_ci, nightshift_git, nightshift_pr, nightshift_report, nightshift_todo, proc
from shifts_lib.nightshift_gh import LIST_LIMIT, GitHub
from shifts_lib.nightshift_model import DEFERRED, QUEUED, SKIPPED, Settings, Unit, batches, overlaps
from shifts_lib.nightshift_state import TodoState, TransientState
from shifts_lib.nightshift_unit import Context, build, classify, guarded, record_transient_failure
from shifts_lib.nightshift_verify import read_verifier, run_verifier

SIGNALS = (signal.SIGHUP, signal.SIGINT, signal.SIGTERM)


class Interrupted(BaseException):
    """A signal asked the run to stop. Not an Exception, so no step swallows it."""

    def __init__(self, number: int):
        super().__init__(f"stopped by {signal.Signals(number).name}")
        self.number = number


def execute(settings: Settings) -> int:
    """Run once. Returns 0 when the run finished, 1 when it stopped early."""
    for tool in ("git", "gh", settings.runtime):
        if shutil.which(tool) is None:
            raise ShiftsError(f"{tool} is not installed or not on PATH")
    run_id = _new_run_id(settings.state_dir)
    with _signals(), nightshift_git.RunLock(settings.state_dir, run_id) as lock:
        print(f"nightshift: run {run_id} started in {settings.checkout}", file=sys.stderr)
        run = Run(settings, run_id)
        if lock.reclaimed:
            run.notes.append(lock.reclaimed)
        try:
            run.work()
        except ShiftsError as error:
            run.problem = str(error)
        except Interrupted as error:
            run.problem = str(error)
            return 128 + error.number
        except BaseException as error:
            run.problem = f"internal error: {error!r}"
            raise
        finally:
            _ignore_signals()
            run.close()
    return 1 if run.problem else 0


def _new_run_id(state_dir: Path) -> str:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    run_id, copy = stamp, 1
    while (state_dir / "runs" / run_id).exists():
        copy += 1
        run_id = f"{stamp}-{copy}"
    return run_id


class _signals:
    """Turn the first stop signal into `Interrupted`, and ignore any after it.

    The report and the cleanup run after the first one and must not be cut short.
    """

    def __enter__(self):
        self.before = {number: signal.signal(number, self._stop) for number in SIGNALS}

    def __exit__(self, *_):
        for number, handler in self.before.items():
            signal.signal(number, handler)

    @staticmethod
    def _stop(number, _frame):
        _ignore_signals()
        raise Interrupted(number)


def _ignore_signals() -> None:
    for number in SIGNALS:
        signal.signal(number, signal.SIG_IGN)


class Run:
    def __init__(self, settings: Settings, run_id: str):
        self.settings = settings
        self.run_id = run_id
        self.run_dir = settings.state_dir / "runs" / run_id
        self.base_tree = self.run_dir / "base"
        self.base_sha = ""
        self.units: list[Unit] = []
        self.notes: list[str] = []
        self.problem: str | None = None

    # --- the work

    def work(self) -> None:
        context, prs, issues = self._preflight()
        self._read_queue(context, prs, issues)
        chosen = self._classify(context)
        if self.problem:
            return
        for batch in batches(chosen, self.settings.limit):
            self._parallel(build, context, batch)

    def _preflight(self) -> tuple[Context, list[dict], list[dict]]:
        checkout = self.settings.checkout
        github = GitHub(checkout)
        default = github.default_branch()
        base = self.settings.base or default
        base_sha = self.base_sha = nightshift_git.fetch_base(checkout, base)
        self.notes.append(f"Base: {base} at {base_sha[:12]}. Logs: {self.run_dir}")
        self.run_dir.mkdir(parents=True)

        nightshift_git.add_base_worktree(checkout, self.base_tree, base_sha)
        verifier = read_verifier(self.base_tree)
        broken = run_verifier(verifier, self.base_tree, self.run_dir / "base-verifier.log")
        if broken:
            # No worker could tell its own breakage from what was already there.
            raise ShiftsError(f"{broken} on the base branch, before any change. Fix {base} first")
        self.notes.append(f"Verifier on the base: passed (`{verifier}`)")

        spec_areas = nightshift_todo.discover_areas(self.base_tree)
        if spec_areas:
            self.notes.append(f"Spec areas: {', '.join(spec_areas)}")
        tracker, issues = self._select_tracker(github)

        expect_ci = nightshift_ci.expected(github, self.base_tree, base_sha)
        prs = github.open_prs()
        if len(prs) >= LIST_LIMIT:
            self.notes.append(f"Only the newest {LIST_LIMIT} open PRs were checked for earlier work")
        for pr in prs:
            if pr["headRefName"].startswith("nightshift/"):
                state = "draft" if pr["isDraft"] else "ready"
                self.notes.append(f"Still open from an earlier run ({state}): {pr['url']} {pr['title']}")
        open_pr_areas = tuple(nightshift_pr.extract_open_pr_areas(prs, self.base_tree, spec_areas))
        if open_pr_areas:
            busy_names = ", ".join(sorted({area for area, _ in open_pr_areas}))
            self.notes.append(f"Busy areas from open Nightshift PRs: {busy_names}")
        todo_state = TodoState.load(self.settings.state_dir) if tracker == "todo" else None
        transient_state = TransientState.load(self.settings.state_dir)
        context = Context(
            self.settings, github, self.run_dir, self.run_id, base, base_sha,
            self.base_tree, verifier, expect_ci, tuple(spec_areas), tracker,
            self.units, todo_state, transient_state, open_pr_areas,
        )
        return context, prs, issues

    def _select_tracker(self, github: GitHub) -> tuple[str, list[dict]]:
        mode = self.settings.tracker
        if mode == "todo":
            self.notes.append("Tracker: todo (docs/todo/)")
            return "todo", []
        if mode == "issues":
            github.ensure_labels()
            self.notes.append("Tracker: issues (GitHub issues labeled `nightshift`)")
            return "issues", github.queue()
        issues = github.queue()
        todo_files = nightshift_todo.list_todo_files(self.base_tree)
        if issues:
            github.ensure_labels()
            self.notes.append(f"Tracker: issues (auto: {len(issues)} open `nightshift` issue(s))")
            return "issues", issues
        if todo_files:
            self.notes.append(
                f"Tracker: todo (auto: no open `nightshift` issues; {len(todo_files)} file(s) in docs/todo/)"
            )
            return "todo", []
        github.ensure_labels()
        self.notes.append("Tracker: issues (auto: no open `nightshift` issues and no docs/todo/*.md)")
        return "issues", []

    def _read_queue(self, context: Context, prs: list[dict], issues: list[dict]) -> None:
        if context.tracker == "todo":
            loaded = nightshift_todo.load_queue(context.base_tree, context.spec_areas, prs, context.todo_state)
            if prs and any(unit.status == QUEUED for unit in loaded):
                files_by_number = context.github.open_pr_files()
                nightshift_todo.apply_pr_file_dedup(loaded, prs, files_by_number)
            self.units.extend(loaded)
            return
        for issue in issues:
            unit = Unit(issue["number"], issue["title"], issue["url"])
            covering = context.github.covering(prs, unit.number)
            if covering:
                unit.finish(SKIPPED, f"an open PR already covers it: {covering['url']}")
            self.units.append(unit)

    def _classify(self, context: Context) -> list[Unit]:
        """Classify oldest first, selecting at most one unit per area up to `max`."""
        waiting = [unit for unit in self.units if unit.status == QUEUED]
        busy: list[tuple[str, str]] = list(context.open_pr_areas)
        selected: list[Unit] = []
        while waiting and len(selected) < self.settings.max:
            size = min(self.settings.limit, self.settings.max - len(selected))
            wave, waiting = waiting[:size], waiting[size:]
            self._parallel(classify, context, wave, defer_transient=True)
            if wave and all(unit.transient_error for unit in wave):
                self.problem = (
                    f"all {len(wave)} classify worker(s) failed with runtime errors "
                    f"(possible outage); aborting run: {wave[0].detail}"
                )
                return []
            for unit in wave:
                if unit.transient_error:
                    record_transient_failure(context, unit)
                    continue
                if unit.status != QUEUED:
                    continue
                blocker = next((owner for area, owner in busy if overlaps(unit.area, area)), None)
                if blocker is not None:
                    unit.finish(DEFERRED, f"area `{unit.area}` already taken by {blocker}")
                else:
                    busy.append((unit.area, unit.display_id))
                    selected.append(unit)
        return selected

    def _parallel(self, step, context: Context, units: list[Unit], *, defer_transient: bool = False) -> None:
        """Run `step` on every unit at once and wait for all of them."""
        with ThreadPoolExecutor(max_workers=self.settings.limit) as pool:
            try:
                futures = [
                    pool.submit(guarded, step, context, unit, defer_transient=defer_transient) for unit in units
                ]
                for future in futures:
                    future.result()
            except BaseException:
                # Leaving the pool waits for its threads, so end what they wait on.
                proc.stop_all()
                raise

    # --- afterwards, however it went

    def close(self) -> None:
        """Clean up, then write and print the report. Never raises."""
        proc.stop_all()
        proc.resume()
        self._attempt("clean up", self._remove_worktrees)
        text = nightshift_report.render(self.run_id, self.units, self.notes, self.problem)
        print(text)
        self._attempt("write the report", lambda: nightshift_report.write(self.settings.state_dir, text))

    def _attempt(self, what: str, step) -> None:
        try:
            step()
        except Exception as error:  # noqa: BLE001 - the steps after this one still have to run
            self.notes.append(f"Could not {what}: {error}")
            print(f"nightshift: could not {what}: {error}", file=sys.stderr)

    def _remove_worktrees(self) -> None:
        checkout = self.settings.checkout
        if self.base_tree.exists():
            # Only ever used to read and test the base, so nothing in it is work.
            self._attempt("remove the base worktree", self._remove_base)
        for unit in self.units:
            if not unit.worktree:
                continue
            try:
                kept = self._unsaved(unit)
                if not kept:
                    nightshift_git.remove_worktree(checkout, unit.worktree)
            except ShiftsError as error:
                kept = str(error)
            if kept:
                self.notes.append(
                    f"Kept the worktree for {unit.display_id}, {unit.worktree} on {unit.branch}: {kept}"
                )

    def _remove_base(self) -> None:
        nightshift_git.remove_worktree(self.settings.checkout, self.base_tree, force=True)

    def _unsaved(self, unit: Unit) -> str:
        """What would be lost with the worktree, if anything."""
        if not nightshift_git.is_clean(unit.worktree):
            return "it has uncommitted changes"
        if nightshift_git.head(unit.worktree) not in (unit.pushed, self.base_sha):
            return "it has commits that were not pushed"
        return ""
