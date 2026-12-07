"""The rules of the burndown and burnup, with hand-computed numbers."""
import datetime as dt
import unittest

from tests.unit.burn_charts.helpers import analyze, at, base, burn, by_date, issue, period


class ScopeAndDoneTest(unittest.TestCase):
    def test_untouched_scope_stays_flat(self):
        res = analyze(base())
        self.assertEqual(res["initial"], 50)
        self.assertEqual(set(by_date(res, "scope").values()), {50})
        self.assertEqual(set(by_date(res, "done").values()), {0})
        self.assertEqual(len(res["days"]), 12)

    def test_done_counts_from_the_day_it_closed(self):
        res = analyze(base(9) + [issue("C", closed="03-05")])
        done = by_date(res, "done")
        self.assertEqual((done["03-04"], done["03-05"], done["03-13"]), (0, 5, 5))
        self.assertEqual(by_date(res, "remaining")["03-05"], 45)

    def test_addition_is_a_step_up(self):
        res = analyze(base() + [issue("A", start=None, moves=[("03-05", "S")])])
        scope, remaining = by_date(res, "scope"), by_date(res, "remaining")
        self.assertEqual((scope["03-04"], scope["03-05"]), (50, 55))
        self.assertEqual((remaining["03-04"], remaining["03-05"]), (50, 55))
        self.assertEqual(res["initial"], 50)

    def test_removal_is_a_step_down(self):
        res = analyze(base(9) + [issue("R", moves=[("03-06", None)])])
        self.assertEqual((by_date(res, "scope")["03-05"], by_date(res, "scope")["03-06"]), (50, 45))

    def test_cancelled_leaves_the_scope_and_is_not_done(self):
        res = analyze(base(9) + [issue("X", cancelled="03-06", closed="03-06")])
        self.assertEqual((by_date(res, "scope")["03-06"], by_date(res, "done")["03-06"]), (45, 0))

    def test_re_estimate_changes_the_scope_from_that_day(self):
        res = analyze(base(9) + [issue("E", estimates=[("03-04", 8.0)], first_points=5.0)])
        self.assertEqual((by_date(res, "scope")["03-03"], by_date(res, "scope")["03-04"]), (50, 53))

    def test_created_inside_the_period_enters_on_its_day(self):
        res = analyze(base() + [issue("N", created="03-09")])
        self.assertEqual((by_date(res, "scope")["03-06"], by_date(res, "scope")["03-09"]), (50, 55))

    def test_done_then_moved_out_leaves_both_lines(self):
        res = analyze(base(9) + [issue("M", closed="03-04", moves=[("03-06", "N")])])
        self.assertEqual((by_date(res, "done")["03-05"], by_date(res, "done")["03-06"]), (5, 0))
        self.assertEqual(by_date(res, "scope")["03-06"], 45)

    def test_other_periods_are_ignored(self):
        res = analyze(base() + [issue("O", start="O"), issue("X", start="N", closed="03-05")])
        self.assertEqual(set(by_date(res, "scope").values()), {50})


class IdealTest(unittest.TestCase):
    def test_falls_on_working_days_only(self):
        ideal = by_date(analyze(base(9)), "ideal")  # 45 points over 9 working days: 5 a day
        self.assertEqual((ideal["03-02"], ideal["03-03"], ideal["03-06"]), (45, 40, 25))
        self.assertEqual((ideal["03-07"], ideal["03-08"]), (25, 25))  # the weekend
        self.assertEqual((ideal["03-09"], ideal["03-13"]), (20, 0))

    def test_starts_from_the_initial_scope_not_the_current(self):
        res = analyze(base(9) + [issue("A", start=None, moves=[("03-05", "S")])])
        self.assertEqual((res["initial"], by_date(res, "ideal")["03-02"]), (45, 45))

    def test_grace_days_move_the_start_of_the_ideal(self):
        res = analyze(base(9) + [issue("A", start=None, moves=[("03-04", "S")])], grace_days=2)
        ideal = by_date(res, "ideal")
        self.assertEqual((res["initial"], res["cutoff"]), (50, "2026-03-04"))
        self.assertEqual((ideal["03-03"], ideal["03-04"], ideal["03-13"]), (50, 50, 0))
        self.assertAlmostEqual(ideal["03-05"], 50 * 6 / 7)  # 7 working days after the cutoff

    def test_one_day_period_keeps_the_initial(self):
        self.assertEqual(burn.ideal_line(10, dt.date(2026, 3, 2), dt.date(2026, 3, 2), [dt.date(2026, 3, 2)]), [10])

    def test_period_ending_on_a_weekend(self):
        days = burn.days_between(dt.date(2026, 3, 6), dt.date(2026, 3, 8))  # Friday to Sunday
        self.assertEqual(burn.ideal_line(10, days[0], days[-1], days), [10, 0.0, 0.0])


class CurrentPeriodTest(unittest.TestCase):
    def test_days_after_today_have_only_the_ideal(self):
        res = analyze(base(), today=dt.date(2026, 3, 5))
        self.assertEqual(by_date(res, "remaining")["03-05"], 50)
        self.assertIsNone(by_date(res, "remaining")["03-06"])
        self.assertIsNotNone(by_date(res, "ideal")["03-06"])
        self.assertEqual(res["summary"]["date"], "2026-03-05")
        self.assertTrue(any("still running" in n for n in res["notes"]))

    def test_upcoming_period_has_nothing_to_chart(self):
        res = analyze(base(), today=dt.date(2026, 3, 1))
        self.assertIsNone(res["summary"])
        self.assertTrue(any("has not started" in n for n in res["notes"]))


class PaceTest(unittest.TestCase):
    def test_behind(self):
        s = analyze(base(9), today=dt.date(2026, 3, 6))["summary"]  # 45 left, ideal 25
        self.assertEqual((s["pace"], s["gap"]), ("behind", 20))

    def test_ahead(self):
        items = [issue(f"C{n}", closed="03-03") for n in range(9)]
        s = analyze(items, today=dt.date(2026, 3, 6))["summary"]
        self.assertEqual((s["pace"], s["remaining"], s["done_share"]), ("ahead", 0, 1.0))

    def test_close_to_the_ideal_is_on_track(self):
        items = base(5) + [issue(f"C{n}", closed="03-06") for n in range(4)]  # 25 left, ideal 25
        self.assertEqual(analyze(items, today=dt.date(2026, 3, 6))["summary"]["pace"], "on track")

    def test_scope_change_since_the_start(self):
        res = analyze(base() + [issue("A", start=None, moves=[("03-05", "S")]), issue("R", moves=[("03-06", None)])])
        self.assertEqual(res["summary"]["scope_change"], 0)
        self.assertTrue(res["summary"]["finished"])


class UnitTest(unittest.TestCase):
    def test_unpointed_work_switches_to_issues(self):
        res = analyze(base(3) + [issue("U", points=None)])
        self.assertEqual((res["unit"], res["initial"]), ("issues", 4))
        self.assertTrue(any("no points" in n for n in res["notes"]))

    def test_points_forced_counts_unpointed_as_zero(self):
        res = analyze(base(3) + [issue("U", points=None)], unit="points")
        self.assertEqual((res["unit"], res["initial"]), ("points", 15))

    def test_count(self):
        self.assertEqual(analyze(base(3), unit="count")["initial"], 3)


class DaysTest(unittest.TestCase):
    def test_timezone_decides_the_day_of_a_close(self):
        items = base(9) + [issue("C", closed="03-05T22:00:00-03:00")]
        utc = by_date(analyze(items), "done")
        brasilia = by_date(analyze(items, tz=dt.timezone(dt.timedelta(hours=-3))), "done")
        self.assertEqual((utc["03-05"], brasilia["03-05"]), (0, 5))


class ChooseTest(unittest.TestCase):
    def periods(self, today):
        return burn.mark_status([period(name="Sprint 1"), period(id="T", name="Sprint 2", start="2026-03-16",
                                                                  end="2026-03-27")], today)

    def test_the_current_one_by_default(self):
        self.assertEqual(burn.choose(self.periods(dt.date(2026, 3, 18)), None)["name"], "Sprint 2")

    def test_a_named_one_ignores_case_and_spaces(self):
        self.assertEqual(burn.choose(self.periods(dt.date(2026, 3, 18)), " sprint 1 ")["id"], "S")

    def test_unknown_name_lists_the_periods(self):
        with self.assertRaises(SystemExit) as stop:
            burn.choose(self.periods(dt.date(2026, 3, 18)), "Sprint 9")
        self.assertIn("Available: Sprint 1, Sprint 2", str(stop.exception.code))

    def test_none_running_asks_the_user(self):
        with self.assertRaises(SystemExit) as stop:
            burn.choose(self.periods(dt.date(2026, 3, 14)), None)
        self.assertIn("ASK THE USER", str(stop.exception.code))
        self.assertIn("Sprint 1 (finished)", str(stop.exception.code))


class HistoryNotesTest(unittest.TestCase):
    def test_missing_history_is_noted(self):
        res = analyze(base(2) + [issue("H", missing_history=True)])
        self.assertTrue(any("1 of 3 issue(s) have no milestone history" in n for n in res["notes"]))


if __name__ == "__main__":
    unittest.main()
