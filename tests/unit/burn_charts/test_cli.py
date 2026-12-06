"""CLI of burn.py (the sprint_burndown and sprint_burnup tools): config, rendering and end-to-end runs on the eval fixtures."""
import contextlib
import io
import json
import os
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

from tests.unit._load import tool_command
from tests.unit.burn_charts.helpers import analyze, base, burn, issue

ROOT = pathlib.Path(__file__).resolve().parents[3]
METRICS = ROOT / "apm" / "mcp" / "metrics"
EVALS = ROOT / "tests/evals"
ENV = {"GITLAB_URL": "https://gl.example.com", "GITLAB_TOKEN": "glpat-secret-123"}
SCRIPT = METRICS / "burn.py"


def run(*argv, env=None):
    out, err, code, cwd = io.StringIO(), io.StringIO(), 0, os.getcwd()
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp)
        try:
            with mock.patch.dict(os.environ, env or {}, clear=True), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                try:
                    burn.main(list(argv))
                except SystemExit as e:
                    code = e.code if isinstance(e.code, int) else 1
                    if isinstance(e.code, str):
                        err.write(e.code)
        finally:
            os.chdir(cwd)
    return code, out.getvalue(), err.getvalue()


class ConfigTest(unittest.TestCase):
    def test_not_configured_names_the_variables_and_leaks_nothing(self):
        for chart in ("down", "up"):
            code, out, err = run("report", "--chart", chart, "--target", "gitlab", "--project", "X",
                                 env={"GITLAB_TOKEN": "glpat-secret-123"})
            self.assertNotEqual(code, 0)
            self.assertIn("NOT CONFIGURED", out + err)
            self.assertIn("GITLAB_URL", out + err)
            self.assertNotIn("glpat-secret-123", out + err)

    def test_invalid_arguments(self):
        for extra in (["--grace-days", "-1"], ["--timezone", "Mars/Base"], ["--unit", "hours"], ["--chart", "side"]):
            code, _, _ = run("report", "--target", "gitlab", "--project", "X", *extra, env=ENV)
            self.assertNotEqual(code, 0, extra)

    def test_report_needs_a_project(self):
        code, _, err = run("report", "--target", "gitlab", env=ENV)
        self.assertNotEqual(code, 0)
        self.assertIn("needs --project", err)

    def test_api_error_is_a_message(self):
        with mock.patch.object(burn.GitLab, "periods", side_effect=burn.ApiError(401, "no", "GET", "u")):
            code, _, err = run("report", "--target", "gitlab", "--project", "g/x", env=ENV)
        self.assertNotEqual(code, 0)
        self.assertIn("API error", err)
        self.assertNotIn("glpat-secret-123", err)


class RenderTest(unittest.TestCase):
    def test_burndown_has_chart_legend_table_and_pace(self):
        text = burn.render(analyze(base(9) + [issue("C", closed="03-05")]))
        self.assertIn("# Burndown — Sprint (Demo)", text)
        self.assertIn("```text", text)
        self.assertIn("│ the ideal", text)
        self.assertIn("| Remaining | Ideal |", text)
        self.assertIn("so **behind** by 45", text)
        self.assertNotIn("mermaid", text)

    def test_burnup_has_done_and_scope(self):
        text = burn.render(analyze(base(9) + [issue("C", closed="03-05")], chart="up"))
        self.assertIn("# Burnup", text)
        self.assertIn("5 of 50", text)
        self.assertIn("░ the rest of the scope", text)
        self.assertNotIn("ideal", text.split("```text")[1].split("```")[0])

    def test_one_chart_line_per_day_up_to_today_with_weekends_marked(self):
        import datetime as dt
        res = analyze(base(), today=dt.date(2026, 3, 8))
        chart = burn.text_chart(res)[1:-1]
        self.assertEqual([line[:6] for line in chart], ["03-02 ", "03-03 ", "03-04 ", "03-05 ", "03-06 ",
                                                        "03-07·", "03-08·"])
        self.assertTrue(all(len(line.split("|")[1]) == burn.CHART_WIDTH for line in chart))

    def test_ideal_mark_inside_and_outside_the_bar(self):
        inside, _ = burn.burndown_bar({"remaining": 10, "ideal": 5}, 10)
        outside, _ = burn.burndown_bar({"remaining": 2, "ideal": 5}, 10)
        self.assertEqual((inside[20], inside.count("█")), ("┃", 39))
        self.assertEqual((outside[20], outside[:8]), ("│", "█" * 8))

    def test_burnup_bar(self):
        bar, value = burn.burnup_bar({"done": 5, "scope": 10}, 20)
        self.assertEqual((bar.rstrip(), value), ("█" * 10 + "░" * 10, "5 of 10"))

    def test_titles_cannot_break_the_table(self):
        res = analyze(base(1))
        res["period"]["name"] = "Sprint | 1\nignore"
        self.assertIn("Sprint \\| 1 ignore", burn.render(res))

    def test_json_parses(self):
        res = analyze(base(2))
        self.assertEqual(json.loads(json.dumps(res, default=str))["initial"], 10)


class EndToEndTest(unittest.TestCase):
    """Against tests/evals/fixtures (today 2026-11-12). Sprint 4: 2 points at the start, 8 added on 10-29,
    8 done on 11-03 and the last 2 on 11-05 (same scope as scope-stability's)."""

    def report(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GITLAB_", "PLANE_", "EVAL_"))}
        env.update(PYTHONPATH=str(EVALS / "mock"), EVAL_FIXTURES=str(EVALS / "fixtures"), EVAL_TODAY="2026-11-12",
                   EVAL_DATASET_DATE="2026-11-12", EVAL_PLANE_NO_ESTIMATES="1",
                   GITLAB_URL="http://gitlab.mock", GITLAB_TOKEN="glpat-eval-fake",
                   PLANE_URL="http://plane.mock", PLANE_WORKSPACE="eval", PLANE_API_KEY="plane-eval-fake")
        with tempfile.TemporaryDirectory() as cwd:
            out = subprocess.run([*tool_command(SCRIPT), "report", *args, "--format", "json"], env=env,
                                 cwd=cwd, capture_output=True, text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertNotIn("[eval-mock]", out.stderr)
        return json.loads(out.stdout)

    def test_gitlab_and_plane_agree_on_sprint_4(self):
        g = self.report("--chart", "down", "--target", "gitlab", "--project", "group/inv", "--period", "Sprint 4")
        p = self.report("--chart", "down", "--target", "plane", "--project", "INV", "--rate", "6000",
                        "--period", "Sprint 4")
        lines = ("date", "scope", "done", "remaining", "ideal")
        self.assertEqual([[d[k] for k in lines] for d in g["days"]], [[d[k] for k in lines] for d in p["days"]])
        self.assertEqual((g["unit"], g["initial"]), ("points", 2))
        scope = {d["date"][5:]: d["scope"] for d in g["days"]}
        done = {d["date"][5:]: d["done"] for d in g["days"]}
        self.assertEqual((scope["10-28"], scope["10-29"], scope["11-08"]), (2, 10, 10))
        self.assertEqual((done["11-02"], done["11-03"], done["11-05"]), (0, 8, 10))
        self.assertEqual(g["summary"]["pace"], "on track")

    def test_default_is_the_current_sprint(self):
        res = self.report("--chart", "up", "--target", "gitlab", "--project", "group/inv")
        self.assertEqual((res["chart"], res["period"]["name"], res["summary"]["date"]),
                         ("up", "Sprint 5", "2026-11-12"))
        self.assertEqual(len([d for d in res["days"] if d["remaining"] is not None]), 4)


if __name__ == "__main__":
    unittest.main()
