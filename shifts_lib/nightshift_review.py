"""Python-owned clean-context reviewer subprocess and bounded review-fix pass."""

from __future__ import annotations

import re
from pathlib import Path

from shifts_lib import ShiftsError, nightshift_agent, nightshift_git
from shifts_lib.nightshift_agent import Job, JobError
from shifts_lib.nightshift_model import Unit
from shifts_lib.nightshift_verify import run_verifier

_HIGH_RISK_PATH = re.compile(
    r"(?:^|/|_|-)(?:auth|security|crypto|secret|token|session|permission|oauth|jwt|rbac|acl|"
    r"lock|mutex|concurren|thread|async|sync|migrat|schema|storage|persist|database|db|sql|"
    r"sqlite|state|trust|sandbox|proc)(?:$|/|_|-|\.)",
    re.IGNORECASE,
)
_HIGH_RISK_DIFF = re.compile(
    r"\b(?:threading|multiprocessing|asyncio|mutex|rwlock|atomic|flock|O_EXCL|os\.replace|"
    r"sqlite3|CREATE\s+TABLE|ALTER\s+TABLE|password|secret|hmac|subprocess|Popen)\b",
    re.IGNORECASE,
)


def select_seat(worktree: Path, base_sha: str, head_sha: str) -> str:
    """Choose `reviewer-deep` for high-risk diffs, otherwise `reviewer`."""
    try:
        names = nightshift_git.git(worktree, "diff", "--name-only", f"{base_sha}..{head_sha}")
    except ShiftsError:
        return "reviewer"
    if any(_HIGH_RISK_PATH.search(path) for path in names.splitlines() if path.strip()):
        return "reviewer-deep"
    try:
        patch = nightshift_git.git(worktree, "diff", "--unified=0", f"{base_sha}..{head_sha}")
    except ShiftsError:
        return "reviewer"
    for line in patch.splitlines():
        if line.startswith("+") and not line.startswith("+++") and _HIGH_RISK_DIFF.search(line[1:]):
            return "reviewer-deep"
    return "reviewer"


def _contract_source(folder: Path, unit: Unit) -> Path:
    """Return the authoritative approved issue/todo JSON written before build ran."""
    source = folder / ("todo.json" if unit.is_todo else "issue.json")
    if source.is_file():
        return source
    fallback = folder / "contract-source.md"
    if unit.is_todo:
        text = f"The todo at `{unit.todo_path}`, as it was when nightshift started.\n"
    else:
        text = f"Issue #{unit.number}: {unit.title}\n"
    fallback.write_text(text, encoding="utf-8")
    return fallback


def _committed_plans(worktree: Path, base_sha: str, head_sha: str) -> list[str]:
    try:
        names = nightshift_git.git(worktree, "diff", "--name-only", "--diff-filter=AM", f"{base_sha}..{head_sha}")
    except ShiftsError:
        return []
    return [
        path.strip()
        for path in names.splitlines()
        if path.strip().startswith("docs/plans/") and path.strip().endswith(".md")
    ]


def _append_notes(result: dict, lines: list[str]) -> None:
    clean = [line.strip() for line in lines if line and line.strip()]
    if not clean:
        return
    existing = (result.get("review_notes") or "").strip()
    added = "\n".join(clean)
    result["review_notes"] = f"{existing}\n{added}".strip() if existing else added


def run_review(
    context,
    unit: Unit,
    *,
    base_sha: str,
    head_sha: str,
    verifier_log: Path,
    contract_path: Path,
    job_name: str = "review",
    findings_path: Path | None = None,
) -> tuple[str, dict]:
    """Spawn a clean-context reviewer subprocess with approved contract, diff, and verifier output."""
    folder = context.folder(unit)
    seat = select_seat(unit.worktree, base_sha, head_sha)
    diff_file = folder / f"{job_name}.diff"
    diff_text = nightshift_git.git(unit.worktree, "diff", f"{base_sha}..{head_sha}")
    diff_file.write_text(diff_text + ("\n" if diff_text else ""), encoding="utf-8")

    facts = {
        "seat": seat,
        "base": base_sha,
        "head": head_sha,
        "contract": str(contract_path),
        "diff": str(diff_file),
        "verifier": f"`{context.verifier}`",
        "verifier output": str(verifier_log),
    }
    plans = _committed_plans(unit.worktree, context.base_sha, head_sha)
    if plans:
        facts["plan"] = ", ".join(plans)
    if findings_path is not None:
        facts["previous findings"] = str(findings_path)

    review = nightshift_agent.run(context.settings, Job(job_name, unit.worktree, folder, facts))
    if nightshift_git.head(unit.worktree) != head_sha or not nightshift_git.is_clean(unit.worktree):
        raise JobError(f"the {job_name} worker modified the worktree")
    return seat, review


def review_and_fix(
    context,
    unit: Unit,
    result: dict,
    build_facts: dict[str, str],
    verifier_log: Path,
) -> list[str]:
    """Run clean-context review; on Blocking findings, run one bounded fix pass and re-verify."""
    folder = context.folder(unit)
    contract_path = _contract_source(folder, unit)
    head_sha = nightshift_git.head(unit.worktree)

    try:
        seat, review = run_review(
            context,
            unit,
            base_sha=context.base_sha,
            head_sha=head_sha,
            verifier_log=verifier_log,
            contract_path=contract_path,
            job_name="review",
        )
    except JobError as error:
        unit.review = "failed"
        return [f"review failed: {error}"]

    if review["verdict"] == "pass":
        unit.review = "pass"
        _append_notes(result, [f"- Minor ({seat}): {item}" for item in review["minors"]])
        return []

    blocking = review["blocking"]
    findings_file = folder / "review-findings.md"
    findings_file.write_text("\n".join(f"- {item}" for item in blocking) + "\n", encoding="utf-8")

    fix_facts = {**build_facts, "base": head_sha, "findings": str(findings_file)}
    try:
        fix = nightshift_agent.run(context.settings, Job("fix-review", unit.worktree, folder, fix_facts))
    except JobError as error:
        fix = {"outcome": "failed", "reason": str(error)}
    if fix["outcome"] == "failed":
        unit.review = "blocked"
        return [f"review blocked ({'; '.join(blocking)}); fix pass failed: {fix['reason']}"]

    problem = nightshift_git.tree_problem(unit.worktree, unit.branch, head_sha)
    new_head = nightshift_git.head(unit.worktree)
    if problem or new_head == head_sha:
        unit.review = "blocked"
        return [f"review blocked ({'; '.join(blocking)}); {problem or 'fix pass committed nothing'}"]
    if not nightshift_git.is_clean(unit.worktree):
        unit.review = "blocked"
        return ["fix pass left uncommitted changes, so the verifier could not judge the commit"]

    fix_log = folder / "verifier-fix-review.log"
    broken = run_verifier(context.verifier, unit.worktree, fix_log)
    if broken:
        unit.review = "blocked"
        return [broken, f"review blocked: {'; '.join(blocking)}"]

    try:
        recheck_seat, recheck = run_review(
            context,
            unit,
            base_sha=context.base_sha,
            head_sha=new_head,
            verifier_log=fix_log,
            contract_path=contract_path,
            job_name="review-fix",
            findings_path=findings_file,
        )
    except JobError as error:
        unit.review = "blocked"
        return [f"post-fix review failed: {error}"]

    if recheck["verdict"] == "pass":
        unit.review = "pass"
        _append_notes(
            result,
            [
                f"- Resolved {len(blocking)} blocking finding(s) in one fix pass ({fix['summary']}).",
                *(f"- Minor ({recheck_seat}): {item}" for item in recheck["minors"]),
            ],
        )
        return []

    unit.review = "blocked"
    return [f"review blocked after fix pass: {'; '.join(recheck['blocking'])}"]


def review_ci_fix(
    context,
    unit: Unit,
    result: dict,
    pre_fix_sha: str,
    verifier_log: Path,
) -> list[str]:
    """Review the CI-fix commit range `pre_fix_sha..unit.pushed` before marking ready."""
    contract_path = _contract_source(context.folder(unit), unit)
    try:
        seat, review = run_review(
            context,
            unit,
            base_sha=pre_fix_sha,
            head_sha=unit.pushed,
            verifier_log=verifier_log,
            contract_path=contract_path,
            job_name="review-ci",
        )
    except JobError as error:
        unit.review = "blocked"
        return [f"CI fix review failed: {error}"]

    if review["verdict"] == "pass":
        unit.review = "pass"
        _append_notes(result, [f"- CI fix minor ({seat}): {item}" for item in review["minors"]])
        return []

    unit.review = "blocked"
    return [f"CI fix review blocked: {'; '.join(review['blocking'])}"]
