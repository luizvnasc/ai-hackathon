"""kpis.py renders what the other tools return: Mermaid charts, the summary table and the notes."""
import pathlib
import tempfile
import unittest

from tests.unit._load import load

kpis = load("kpi-report", "kpis.py")


def burn_day(date, scope, done, ideal):
    remaining = None if scope is None else scope - done
    return {"date": date, "scope": scope, "done": done, "remaining": remaining, "ideal": ideal}


def burn_result(status="current", days=None, summary=True):
    days = days if days is not None else [burn_day("2026-03-02", 10, 0, 10), burn_day("2026-03-03", 12, 4, 8.5),
                                          burn_day("2026-03-04", None, None, 7)]
    result = {"kind": "milestone", "unit": "points", "today": "2026-03-03", "initial": 10, "cutoff": "2026-03-02",
              "period": {"name": "Sprint 1", "start": "2026-03-02", "end": "2026-03-04", "status": status},
              "days": days, "notes": ["The milestone is still running: the chart ends today (2026-03-03); the table "
                                      "has the ideal of the days left.", "An issue counts as done from its last close."],
              "summary": None}
    if summary:
        result["summary"] = {"date": "2026-03-03", "scope": 12, "done": 4, "remaining": 8, "ideal": 8.5, "gap": -0.5,
                             "pace": "on track", "done_share": 4 / 12, "scope_change": 2,
                             "finished": status == "finished"}
    return result


def period_tool(rows, summary=None, notes=()):
    return {"rows": rows, "summary": summary, "notes": list(notes)}


def results(burn=None, current_name="Sprint 1"):
    velocity = {"kind": "milestone", "unit": "points", "timezone": "UTC", "today": "2026-03-03", "project": "Demo",
                "rows": [{"name": "Sprint 0", "velocity": 9, "scope": 10, "completion": 0.9}],
                "summary": {"median": 9}, "trend_word": "flat", "stability": "stable", "notes": ["velocity note"],
                "current": {"name": "Sprint 1", "done": 4, "scope": 12, "done_pct": 0.33, "elapsed_pct": 0.5,
                            "expected_total": 9, "verdict": "behind"}}
    return {"velocity": velocity,
            "commitment": period_tool([{"name": "Sprint 0", "status": "finished", "committed": 10, "delivered": 9,
                                        "say_do": 0.9}]),
            "stability": period_tool([]), "quality": period_tool([]), "burn": burn, "current_name": current_name,
            "stale": {"stale_count": 1, "open": 3, "stale_days": 14, "by_kind": {"not started": 1}},
            "blocked": {"issues": []}}


class ChartTest(unittest.TestCase):
    def test_bar_chart_with_a_line(self):
        text = kpis.bar_chart("T", ["a", "b"], [1, 2], '"pts"', [3, 4])
        self.assertEqual(text.splitlines(), ["```mermaid", "xychart-beta", '    title "T"', '    x-axis ["a", "b"]',
                                             '    y-axis "pts"', "    bar [1, 2]", "    line [3, 4]", "```"])

    def test_labels_cannot_break_the_chart(self):
        self.assertEqual(kpis.chart_label('Sprint "1"\n] bar [9'), '"Sprint 1 ] bar [9"')

    def test_pie_without_slices_is_none(self):
        self.assertIsNone(kpis.pie_chart("P", [("a", 0)]))
        self.assertIn('"a" : 2', kpis.pie_chart("P", [("a", 2), ("b", 0)]))


class BurnSectionTest(unittest.TestCase):
    def test_current_sprint_draws_burndown_and_burnup_up_to_today(self):
        text = "\n".join(kpis.burn_section(burn_result()))
        self.assertIn("## Sprint burndown and burnup: Sprint 1", text)
        self.assertEqual(text.count("```mermaid"), 2)
        self.assertIn('    x-axis ["03-02", "03-03"]', text)  # no future day: Mermaid lines cannot skip values
        self.assertIn("    bar [10, 8]\n    line [10, 8.5]", text)  # remaining vs ideal
        self.assertIn("    bar [0, 4]\n    line [10, 12]", text)  # done vs scope
        self.assertIn("Burndown: remaining (bars) vs ideal (line), points", text)
        self.assertIn("Burnup: done (bars) vs scope (line), points", text)
        self.assertIn("**On 2026-03-03:** 4 of 12 done, 8 remaining against an ideal of 8.5: **on track**; "
                      "scope change since the start: +2.", text)
        self.assertIn("The charts end today (2026-03-03); the milestone ends on 2026-03-04.", text)
        self.assertNotIn("█", text)

    def test_finished_sprint(self):
        text = "\n".join(kpis.burn_section(burn_result("finished")))
        self.assertIn("**At the end:**", text)
        self.assertNotIn("The charts end today", text)

    def test_no_period_and_not_started(self):
        self.assertIn("No milestone/cycle to chart yet.", kpis.burn_section(None))
        empty = burn_result("upcoming", days=[burn_day("2026-03-02", None, None, 10)], summary=False)
        self.assertIn("It has not started: there is nothing to chart yet.", kpis.burn_section(empty))

    def test_summary_row(self):
        self.assertEqual(kpis.burn_summary(burn_result()),
                         ["Sprint burndown (Sprint 1)", "8 of 12 remaining", "—", "—", "on track"])
        self.assertEqual(kpis.burn_summary(None), ["Sprint burndown", "—", "—", "—", "—"])


class DocumentTest(unittest.TestCase):
    def test_the_burn_section_comes_after_the_period_kpis_and_before_right_now(self):
        text = kpis.render(results(burn_result()), "Demo", "2026-03-03", 6)
        order = [text.index(title) for title in ("## Velocity", "## Delivery quality",
                                                 "## Sprint burndown and burnup", "## Right now")]
        self.assertEqual(order, sorted(order))
        self.assertIn("| Sprint burndown (Sprint 1) | 8 of 12 remaining |", text)

    def test_burn_notes_skip_the_one_about_its_own_table(self):
        notes = kpis.all_notes(results(burn_result()))
        self.assertIn("- velocity: velocity note", notes)
        self.assertIn("- burn: An issue counts as done from its last close.", notes)
        self.assertFalse(any("table" in note for note in notes))

    def test_without_a_burn(self):
        text = kpis.render(results(None, current_name=None), "Demo", "2026-03-03", 6)
        self.assertIn("No milestone/cycle to chart yet.", text)
        self.assertIn("| Sprint burndown | — |", text)


class PeriodChoiceTest(unittest.TestCase):
    def test_burn_period_is_the_current_one_else_the_last_finished(self):
        data = results()
        self.assertEqual(kpis.current_period_name(data), "Sprint 1")
        self.assertEqual(kpis.last_finished_name(data), "Sprint 0")
        data["velocity"]["rows"] = []
        self.assertIsNone(kpis.last_finished_name(data))

    def test_run_burn_without_a_period_runs_nothing(self):
        self.assertIsNone(kpis.run_burn(None, None))


class OutputPathTest(unittest.TestCase):
    def test_default_path(self):
        path = kpis.default_path("Group/Inv App", "2026-03-03", pathlib.Path("/x"))
        self.assertEqual(str(path), "/x/reports/kpi-report-group-inv-app-2026-03-03.md")

    def test_only_relative_markdown_inside_the_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp)
            self.assertEqual(kpis.checked_output("out/r.md", folder), folder / "out" / "r.md")
            self.assertIsNone(kpis.checked_output(None, folder))
            for bad in ("/etc/r.md", "../r.md", "a/../../r.md", "r.txt"):
                with self.assertRaises(SystemExit, msg=bad):
                    kpis.checked_output(bad, folder)
            with tempfile.TemporaryDirectory() as outside:
                (folder / "link").symlink_to(outside)
                with self.assertRaises(SystemExit):
                    kpis.checked_output("link/r.md", folder)


if __name__ == "__main__":
    unittest.main()
