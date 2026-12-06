"""Builders shared by the burndown/burnup tests. The period S runs from Monday 2026-03-02 to Friday 2026-03-13:
9 working days after its start day."""
import argparse
import datetime as dt

from tests.unit._load import load
from tests.unit.scope_stability.helpers import NEXT, OLD, at, issue, period

burn = load("sprint-burndown", "burn.py")
TODAY = dt.date(2026, 4, 1)

__all__ = ["NEXT", "OLD", "at", "issue", "period", "burn", "TODAY", "args", "analyze", "by_date", "base"]


def args(**kw):
    return argparse.Namespace(**{"period": None, "unit": "auto", "grace_days": 0, "chart": "down", **kw})


def analyze(issues, today=TODAY, tz=burn.UTC, periods=None, **kw):
    """The burn of S (or the period named in kw['period'])."""
    periods = burn.mark_status([dict(p) for p in (periods or [OLD, period(), NEXT])], today)
    a = args(**kw)
    p = burn.choose(periods, a.period or "Sprint")
    return burn.analyze("Demo", "milestone", p, issues, a, today, tz)


def by_date(res, field):
    return {d["date"][5:]: d[field] for d in res["days"]}


def base(n=10):
    """n untouched issues of 5 points in the initial scope."""
    return [issue(f"B-{i}") for i in range(n)]
