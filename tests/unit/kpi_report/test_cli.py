"""CLI of kpis.py (the kpi_report tool): config, metrics.yml and end-to-end runs on the eval fixtures."""
import contextlib
import io
import os
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

from tests.unit._load import load, tool_command

kpis = load("kpi-report", "kpis.py")
ROOT = pathlib.Path(__file__).resolve().parents[3]
EVALS = ROOT / "tests/evals"
SCRIPT = ROOT / "apm" / "mcp" / "metrics" / "kpis.py"
ENV = {"GITLAB_URL": "https://gl.example.com", "GITLAB_TOKEN": "glpat-secret-123"}


def run(*argv, env=None, files=None):
    out, err, code, cwd = io.StringIO(), io.StringIO(), 0, os.getcwd()
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in (files or {}).items():
            pathlib.Path(tmp, name).write_text(text)
        os.chdir(tmp)
        try:
            with mock.patch.dict(os.environ, env or {}, clear=True), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                try:
                    kpis.main(list(argv))
                except SystemExit as e:
                    code = e.code if isinstance(e.code, int) else 1
                    if isinstance(e.code, str):
                        err.write(e.code)
        finally:
            os.chdir(cwd)
    return code, out.getvalue(), err.getvalue()


class ConfigTest(unittest.TestCase):
    def test_not_configured_names_the_variables_and_leaks_nothing(self):
        code, out, err = run("report", "--target", "gitlab", "--project", "X", env={"GITLAB_TOKEN": "glpat-secret-123"})
        self.assertNotEqual(code, 0)
        self.assertIn("NOT CONFIGURED", out + err)
        self.assertIn("GITLAB_URL", out + err)
        self.assertNotIn("glpat-secret-123", out + err)

    def test_report_needs_a_project(self):
        code, _, err = run("report", "--target", "gitlab", env=ENV)
        self.assertNotEqual(code, 0)
        self.assertIn("needs --project", err)

    def test_a_bad_output_stops_before_any_api_call(self):
        with mock.patch.object(kpis, "collect") as collect:
            code, _, err = run("report", "--target", "gitlab", "--project", "g/x", "--output", "../x.md", env=ENV)
        self.assertNotEqual(code, 0)
        self.assertIn("--output must be a relative path", err)
        collect.assert_not_called()


class SettingsTest(unittest.TestCase):
    """Regression: --last defaulted to 6 and was passed on, so metrics.yml's `last` never reached the tools."""

    def collected_args(self, *argv, files=None):
        seen = {}

        def stop(args):
            seen.update(vars(args))
            raise kpis.ToolStop("stop")
        with mock.patch.object(kpis, "collect", side_effect=stop):
            run("report", "--target", "gitlab", *argv, env=ENV, files=files)
        return seen

    def test_last_and_project_come_from_metrics_yml(self):
        yml = "defaults:\n  last: 3\n  project:\n    gitlab: group/inv\n"
        seen = self.collected_args(files={"metrics.yml": yml})
        self.assertEqual((seen["last"], seen["project"]), (3, "group/inv"))

    def test_the_call_wins_and_the_code_default_is_6(self):
        self.assertEqual(self.collected_args("--project", "g/x", "--last", "2",
                                             files={"metrics.yml": "defaults:\n  last: 3\n"})["last"], 2)
        self.assertEqual(self.collected_args("--project", "g/x")["last"], 6)


class EndToEndTest(unittest.TestCase):
    """Against tests/evals/fixtures (today 2026-11-12). Sprint 5 is running, day 4 of 14: initial 16 points;
    remaining 16, 11, 13, 14; done 0, 5, 5, 5 of a scope of 16, 16, 18, 19 (as the sprint-burndown tests)."""

    def report(self, *args, command="report", output=True):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GITLAB_", "PLANE_", "EVAL_"))}
        env.update(PYTHONPATH=str(EVALS / "mock"), EVAL_FIXTURES=str(EVALS / "fixtures"), EVAL_TODAY="2026-11-12",
                   EVAL_DATASET_DATE="2026-11-12", EVAL_PLANE_NO_ESTIMATES="1",
                   GITLAB_URL="http://gitlab.mock", GITLAB_TOKEN="glpat-eval-fake",
                   PLANE_URL="http://plane.mock", PLANE_WORKSPACE="eval", PLANE_API_KEY="plane-eval-fake")
        with tempfile.TemporaryDirectory() as cwd:
            where = ["--output", "r.md"] if command == "report" and output else []
            out = subprocess.run([*tool_command(SCRIPT), command, *args, *where], env=env, cwd=cwd,
                                 capture_output=True, text=True, timeout=300)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertNotIn("[eval-mock]", out.stderr)
            written = pathlib.Path(cwd, "r.md")
            return out.stdout, written.read_text() if written.exists() else ""

    def check_sprint_5(self, summary, text):
        self.assertIn("| Sprint burndown (Sprint 5) | 14 of 19 remaining | — | — | behind |", summary)
        section = text.split("## Sprint burndown and burnup: Sprint 5", 1)[1].split("## Right now", 1)[0]
        self.assertEqual(section.count("```mermaid"), 2)
        self.assertIn('x-axis ["11-09", "11-10", "11-11", "11-12"]', section)
        self.assertIn("bar [16, 11, 13, 14]", section)
        self.assertIn("bar [0, 5, 5, 5]\n    line [16, 16, 18, 19]", section)
        self.assertIn("**behind**", section)
        self.assertNotIn("the table has the ideal", text)

    def test_gitlab(self):
        summary, text = self.report("--target", "gitlab", "--project", "group/inv")
        self.check_sprint_5(summary, text)
        self.assertIn("Wrote the KPI report of Inventory to `r.md`.", summary)

    def test_the_default_file_carries_the_sprint(self):
        summary, _ = self.report("--target", "gitlab", "--project", "group/inv", output=False)
        self.assertIn("`reports/kpi-report-group-inv-sprint-5-2026-11-12.md`", summary)

    def test_a_named_finished_sprint_leaves_later_ones_out(self):
        summary, text = self.report("--target", "gitlab", "--project", "group/inv", "--period", "sprint 3")
        self.assertIn("| Sprint burndown (Sprint 3) |", summary)
        self.assertIn("The charts end at Sprint 3", summary)
        self.assertIn('x-axis ["Sprint 1", "Sprint 2", "Sprint 3"]', text)
        self.assertNotIn("Sprint 4", text)
        self.assertNotIn("Sprint 5", text)

    def test_periods_lists_the_milestones(self):
        listing, _ = self.report("--target", "gitlab", "--project", "group/inv", command="periods")
        self.assertIn("| 5 | Sprint 5 | 2026-11-09 | 2026-11-22 | current |", listing)

    def test_plane_agrees(self):
        summary, text = self.report("--target", "plane", "--project", "INV", "--rate", "6000")
        self.check_sprint_5(summary, text)


if __name__ == "__main__":
    unittest.main()
