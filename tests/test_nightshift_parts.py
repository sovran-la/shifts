"""CI polling, the verifier, areas, agent results, `gh` answers, and processes."""

import json
import os
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from helpers import TempCase
from nightshift_case import BAD, GOOD, RUNNING, NightshiftCase
from shifts_lib import ShiftsError, nightshift_agent, nightshift_ci, nightshift_model, nightshift_report, proc
from shifts_lib import nightshift_verify as verify
from shifts_lib.nightshift_gh import GitHub
from shifts_lib.nightshift_model import Unit

STATUS = {"__typename": "StatusContext", "context": "ext", "state": "SUCCESS"}


class CI(unittest.TestCase):
    def wait(self, *looks, expect=True, sha="abc", limit=60, settle=0):
        """Each look is a rollup, or an exception. The last one repeats. Time moves by polls."""
        looks, clock = list(looks), [0.0]

        def view(*_):
            look = looks.pop(0) if len(looks) > 1 else looks[0]
            if isinstance(look, Exception):
                raise look
            return {"headRefOid": sha, "statusCheckRollup": look}

        def pause(seconds):
            clock[0] += seconds

        with (
            mock.patch.multiple(nightshift_ci, LIMIT=limit, SETTLE=settle, POLL=1),
            mock.patch.object(nightshift_ci.time, "monotonic", lambda: clock[0]),
            mock.patch.object(nightshift_ci.proc, "pause", pause),
        ):
            return nightshift_ci.wait(mock.Mock(json=view), "pr", "abc", expect), clock[0]

    def test_outcomes(self):
        other = {**GOOD, "name": "lint"}
        for name, looks, state, detail in (
            ("passes", [[GOOD, STATUS]], "passed", ""),
            ("late to start", [[], [], [RUNNING], [GOOD]], "passed", ""),
            ("fails", [[RUNNING, BAD], [other, BAD]], "failed", "test"),
            ("a second check turns up late and fails", [[other], [other, RUNNING], [other, BAD]], "failed", "test"),
            ("skipped is fine", [[{**GOOD, "conclusion": "SKIPPED"}]], "passed", ""),
            ("cancelled is not", [[{**GOOD, "conclusion": "CANCELLED"}]], "failed", "test"),
            ("a failed status", [[{**STATUS, "state": "ERROR"}]], "failed", "ext"),
            ("gh trouble is survived", [ShiftsError("502"), [GOOD]], "passed", ""),
            ("a rerun replaces the first try", [[
                {**BAD, "startedAt": "2026-01-01T01"}, {**GOOD, "startedAt": "2026-01-01T02"}]], "passed", ""),
        ):
            with self.subTest(name):
                self.assertEqual(self.wait(*looks)[0], nightshift_ci.Result(state, detail))

    def test_timeouts_say_what_was_missing(self):
        for looks, message in (
            ([[]], "no check had started"),
            ([[RUNNING, GOOD | {"name": "x"}]], "still running: test"),
            ([[{**STATUS, "state": "PENDING"}]], "still running: ext"),
            ([ShiftsError("gh is down")], "gh is down"),
        ):
            result, waited = self.wait(*looks)
            self.assertEqual((result.state, waited), ("timed out", 60))
            self.assertIn(message, result.detail)

    def test_no_ci_is_concluded_only_without_any_sign_of_it(self):
        self.assertEqual(self.wait([], expect=False, settle=10), (nightshift_ci.Result("none"), 10))
        self.assertEqual(self.wait([], [], [BAD], expect=False, settle=10)[0].state, "failed")
        self.assertEqual(self.wait([], expect=True, settle=10)[0].state, "timed out")

    def test_results_for_another_commit_do_not_count(self):
        result, _ = self.wait([GOOD], sha="def")
        self.assertEqual(result.state, "timed out")
        self.assertIn("the PR is at def", result.detail)

    def test_a_stopped_run_stops_waiting(self):
        with self.assertRaises(proc.Stopped):
            self.wait(proc.Stopped())


class ExpectsCI(TempCase):
    def test_signs_of_ci(self):
        def github(*answers):
            return mock.Mock(json=mock.Mock(side_effect=answers))

        self.assertFalse(nightshift_ci.expected(github(0, 0), self.tmp, "sha"))
        self.assertTrue(nightshift_ci.expected(github(0, 1), self.tmp, "sha"))
        self.assertTrue(nightshift_ci.expected(github(ShiftsError("down")), self.tmp, "sha"))
        with self.assertRaises(proc.Stopped):
            nightshift_ci.expected(github(proc.Stopped()), self.tmp, "sha")
        self.write(".github/workflows/ci.yaml", "")
        self.assertTrue(nightshift_ci.expected(github(), self.tmp, "sha"))


class Verifier(TempCase):
    def read(self, text):
        self.write("AGENTS.md", text)
        return verify.read_verifier(self.tmp)

    def test_reads_one_command(self):
        for text in (
            "## Verifier\n\nRun it.\n\n```sh\nmake check\n```\n\n```sh\nother\n```\n",
            "# A\n```\nnope\n```\n## verifier \n```\n# all of it\nmake \\\n  check\n```\n",
        ):
            self.assertEqual(self.read(text).split(), ["make", "check"])

    def test_refuses_to_guess(self):
        template = (Path(verify.__file__).parent.parent / "core/templates/AGENTS.md").read_text(encoding="utf-8")
        for text, message in (
            ("# A\n", "no code block"),
            ("## Verifier\n\ntext\n\n## Next\n```\nmake\n```\n", "no code block"),
            ("## Verifier\n```\nmake\n", "no code block"),
            ("## Verifier\n```\na\nb\n```\n", "has to be one command, found 2"),
            ("## Verifier\n```\n```\n", "found 0"),
            (template, "placeholder"),
        ):
            with self.subTest(message), self.assertRaisesRegex(ShiftsError, message):
                self.read(text)
        (self.tmp / "AGENTS.md").unlink()
        with self.assertRaisesRegex(ShiftsError, "cannot read AGENTS.md"):
            verify.read_verifier(self.tmp)

    def test_runs_it_as_written(self):
        log = self.tmp / "log"
        self.assertIsNone(verify.run_verifier("echo hi && true", self.tmp, log))
        self.assertEqual(log.read_text(), "hi\n")
        self.assertEqual(verify.run_verifier("exit 4", self.tmp, log), "the verifier exited 4")
        with mock.patch.object(verify, "TIMEOUT", 0.05):
            self.assertIn("ran longer than", verify.run_verifier("sleep 30", self.tmp, log))


class Areas(TempCase):
    def test_normalize(self):
        self.write("src/auth/x.py", "")
        for area, expected in {
            "src/auth": "src/auth",
            "./src/auth/": "src/auth",
            "src\\auth": "src/auth",
            "src/auth/new.py": "src/auth",
            "login code": ".",
            "/etc": ".",
            "../x": ".",
            ".": ".",
        }.items():
            self.assertEqual(nightshift_model.normalize_area(area, self.tmp), expected)

    def test_batches_keep_one_writer_to_an_area(self):
        def split(limit, *areas):
            units = [Unit(n, "t", area=area) for n, area in enumerate(areas)]
            return [[unit.number for unit in batch] for batch in nightshift_model.batches(units, limit)]

        self.assertEqual(split(3, "a", "b", "c", "d"), [[0, 1, 2], [3]])
        self.assertEqual(split(3, "a", "a/b", "ab", "a"), [[0, 2], [1], [3]])
        self.assertEqual(split(3, "a", ".", "b"), [[0, 2], [1]])
        self.assertEqual(split(3), [])


class AgentResults(TempCase):
    def test_a_result_has_to_be_complete(self):
        job = nightshift_agent.Job("build", self.tmp, self.tmp, {})
        good = {"outcome": "built", "contract": "c", "summary": "s"}
        for text, message in (
            ("{", "no readable result"),
            ("[]", "unknown outcome: None"),
            ('{"outcome": []}', "unknown outcome"),
            ('{"outcome": "fixable"}', "unknown outcome: 'fixable'"),
            (json.dumps({**good, "summary": " "}), "without `summary`"),
            (json.dumps({**good, "contract": 3}), "without `contract`"),
        ):
            self.write("build.json", text)
            with self.subTest(text), self.assertRaisesRegex(nightshift_agent.JobError, message):
                nightshift_agent.read_result(job)
        self.write("build.json", json.dumps(good))
        self.assertEqual(nightshift_agent.read_result(job), good)

        rev = nightshift_agent.Job("review", self.tmp, self.tmp, {})
        for text, message in (
            ('{"verdict": "ok", "blocking": [], "minors": []}', "unknown verdict"),
            ('{"verdict": "pass", "blocking": ["x"], "minors": []}', "with blocking"),
            ('{"verdict": "needs-fixes", "blocking": [], "minors": []}', "without blocking"),
            ('{"verdict": "pass", "blocking": "no", "minors": []}', "invalid `blocking`"),
        ):
            self.write("review.json", text)
            with self.subTest(text), self.assertRaisesRegex(nightshift_agent.JobError, message):
                nightshift_agent.read_result(rev)

    def test_a_worker_that_hangs(self):
        job = nightshift_agent.Job("build", self.tmp, self.tmp, {})
        settings = nightshift_model.Settings(self.tmp, self.tmp)
        with mock.patch.object(nightshift_agent.proc, "run", return_value=proc.Done(-15, timed_out=True)):
            with self.assertRaisesRegex(nightshift_agent.JobError, "ran longer than 180 minutes"):
                nightshift_agent.run(settings, job)


class GhAnswers(NightshiftCase):
    def test_answers_that_make_no_sense(self):
        github = GitHub(self.repo)
        for out, step, message in (
            ("oops", github.queue, "gh issue list did not return JSON"),
            ("done", lambda: github.create_draft("main", "b", "t", self.tmp / "x"), "did not print the PR's address"),
        ):
            with mock.patch.object(proc, "run", return_value=proc.Done(0, out)):
                with self.assertRaisesRegex(ShiftsError, message):
                    step()
        with mock.patch.object(proc, "run", return_value=proc.Done(-15, timed_out=True)):
            with self.assertRaisesRegex(ShiftsError, "gh issue list: timed out"):
                github.queue()


class Reports(TempCase):
    def test_a_report_without_a_run_id_is_kept_too(self):
        for text in ("mine", "mine again"):
            report = self.write("report.md", text)
            os.utime(report, (0, 0))
            nightshift_report.write(self.tmp, "# Nightshift x\n")
        names = sorted(path.name for path in (self.tmp / "reports").iterdir())
        self.assertRegex(" ".join(names), r"\Areport-unknown-\d{8}-\d{6}-2\.md report-unknown-\d{8}-\d{6}\.md\Z")
        self.assertEqual({path.read_text() for path in (self.tmp / "reports").iterdir()}, {"mine", "mine again"})


class Processes(TempCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(proc.resume)

    def alive(self, pid_file):
        try:
            os.kill(int(pid_file.read_text()), 0)
            return True
        except ProcessLookupError:
            return False

    def test_a_timeout_ends_the_whole_tree(self):
        pid = self.tmp / "pid"
        for log in (None, self.tmp / "log"):
            done = proc.run(["sh", "-c", f"sleep 60 & echo $! > '{pid}'; wait"], self.tmp, 0.5, log=log)
            self.assertTrue(done.timed_out)
            self.assertFalse(self.alive(pid))

    def test_one_that_ignores_the_polite_signal_is_killed(self):
        code = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"
        with mock.patch.object(proc, "GRACE", 0.1):
            done = proc.run([sys.executable, "-c", code], self.tmp, 0.7)
        self.assertEqual((done.timed_out, done.code), (True, -9))

    def test_what_a_logged_command_leaves_behind_goes_with_it(self):
        pid = self.tmp / "pid"
        done = proc.run(["sh", "-c", f"sleep 60 & echo $! > '{pid}'"], self.tmp, 10, log=self.tmp / "log")
        self.assertEqual(done.code, 0)
        self.assertFalse(self.alive(pid))

    def test_stopping_ends_what_runs_and_refuses_the_rest(self):
        errors, ready = [], self.tmp / "ready"

        def work():
            try:
                proc.run(["sh", "-c", f"touch '{ready}'; sleep 60"], self.tmp, 60)
            except proc.Stopped as error:
                errors.append(error)

        thread = threading.Thread(target=work)
        thread.start()
        while not ready.exists():
            time.sleep(0.01)
        proc.stop_all()
        thread.join(10)
        self.assertEqual(len(errors), 1)
        for step in (lambda: proc.run(["true"], self.tmp, 5), lambda: proc.pause(5)):
            self.assertRaises(proc.Stopped, step)
        proc.resume()
        self.assertEqual(proc.run(["true"], self.tmp, 5).code, 0)
        proc.pause(0)

    def test_commands_that_cannot_start(self):
        plain = self.write("plain", "not a program")
        for command, cwd, message in (
            (["no-such-program"], self.tmp, "no-such-program is not installed"),
            ([str(plain)], self.tmp, "cannot start"),
            (["true"], self.tmp / "gone", "not a directory"),
        ):
            with self.subTest(message), self.assertRaisesRegex(ShiftsError, message):
                proc.run(command, cwd, 5)

    def test_workers_are_not_nested_and_never_prompt(self):
        os.environ["CLAUDECODE"] = "1"
        out = proc.run(["sh", "-c", 'echo "[$CLAUDECODE]$GIT_TERMINAL_PROMPT"'], self.tmp, 5).out
        self.assertEqual(out, "[]0\n")


if __name__ == "__main__":
    unittest.main()
