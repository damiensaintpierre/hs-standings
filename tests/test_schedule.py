#!/usr/bin/env python3
"""Check that the refresh workflow schedule lands on the requested Central times.

Requested: Monday-Saturday 10:00 AM and 9:00 PM Central, Sunday 12:00 PM Central only.
Simulates every cron entry over full years in both CST and CDT, applies the
workflow's own gate script, and checks the runs that survive.
"""
import datetime
import os
import pathlib
import subprocess
import tempfile
import unittest
from zoneinfo import ZoneInfo

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
WF = ROOT / ".github" / "workflows" / "refresh.yml"
CHI = ZoneInfo("America/Chicago")
UTC = datetime.timezone.utc
DOW = {"0": 6, "1": 0, "2": 1, "3": 2, "4": 3, "5": 4, "6": 5}  # cron dow -> python weekday


def dow_match(field, weekday):
    days = set()
    for part in field.split(","):
        if "-" in part:
            a, b = part.split("-")
            days.update(range(int(a), int(b) + 1))
        elif part == "*":
            days.update(range(7))
        else:
            days.add(int(part))
    return any(DOW[str(d % 7)] == weekday for d in days)


def fires(cron, when_utc):
    minute, hour, dom, month, dow = cron.split()
    assert dom == "*" and month == "*"
    return when_utc.minute == int(minute) and when_utc.hour == int(hour) and dow_match(dow, when_utc.weekday())


def wanted(local):
    if local.weekday() == 6:
        return local.hour == 12 and local.minute == 0
    return (local.hour, local.minute) in ((10, 0), (21, 0))


class ScheduleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wf = yaml.safe_load(WF.read_text())
        trigger = cls.wf.get("on", cls.wf.get(True))
        cls.crons = [c["cron"] for c in trigger["schedule"]]
        cls.dispatch = "workflow_dispatch" in trigger
        cls.gate = next(s for s in cls.wf["jobs"]["refresh"]["steps"] if s.get("id") == "gate")

    def gate_runs(self, sched, offset):
        script = self.gate["run"].replace("$(TZ=America/Chicago date +%z)", offset)
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "out"
            env = dict(os.environ, SCHED=sched, GITHUB_OUTPUT=str(out))
            subprocess.run(["bash", "-c", script], env=env, check=True)
            return "skip=true" not in out.read_text()

    def simulate(self, start_utc, days):
        runs = []
        t = start_utc
        end = start_utc + datetime.timedelta(days=days)
        while t < end:
            for cron in self.crons:
                if fires(cron, t):
                    local = t.astimezone(CHI)
                    off = local.strftime("%z")
                    if self.gate_runs(cron, off):
                        runs.append(local)
            t += datetime.timedelta(minutes=1)
        return runs

    def check_window(self, start_utc, days, label):
        runs = self.simulate(start_utc, days)
        got = sorted((r.date(), r.hour, r.minute) for r in runs)
        expect = []
        d = start_utc.astimezone(CHI).date()
        for i in range(days + 1):
            day = d + datetime.timedelta(days=i)
            slots = [(12, 0)] if day.weekday() == 6 else [(10, 0), (21, 0)]
            for h, m in slots:
                local = datetime.datetime(day.year, day.month, day.day, h, m, tzinfo=CHI)
                if start_utc <= local < start_utc + datetime.timedelta(days=days):
                    expect.append((day, h, m))
        self.assertEqual(got, sorted(expect), label)
        for r in runs:
            self.assertTrue(wanted(r), "%s unexpected run %s" % (label, r))
        # every weekday appears with the right count
        by_day = {}
        for r in runs:
            by_day.setdefault(r.weekday(), set()).add((r.hour, r.minute))
        for wd in range(6):
            self.assertEqual(by_day.get(wd), {(10, 0), (21, 0)}, "%s weekday %d" % (label, wd))
        self.assertEqual(by_day.get(6), {(12, 0)}, label + " Sunday")

    def test_cst_weeks(self):
        # January 2027 is CST (UTC-6). Start Monday Jan 4, 2027 00:00 UTC.
        self.check_window(datetime.datetime(2027, 1, 4, tzinfo=UTC), 14, "CST")

    def test_cdt_weeks(self):
        # July 2027 is CDT (UTC-5). Start Monday July 5, 2027 00:00 UTC.
        self.check_window(datetime.datetime(2027, 7, 5, tzinfo=UTC), 14, "CDT")

    def test_dst_switch_weeks(self):
        # Spring forward Sunday Mar 14, 2027 and fall back Sunday Nov 7, 2027.
        self.check_window(datetime.datetime(2027, 3, 8, 6, tzinfo=UTC), 14, "spring DST")
        self.check_window(datetime.datetime(2027, 11, 1, 5, tzinfo=UTC), 14, "fall DST")

    def test_evening_crons_roll_to_next_utc_day(self):
        self.assertIn("0 3 * * 0,2-6", self.crons)
        self.assertIn("0 2 * * 0,2-6", self.crons)
        # Saturday 9 PM Central -> Sunday UTC
        sat_cst = datetime.datetime(2027, 1, 10, 3, 0, tzinfo=UTC).astimezone(CHI)
        self.assertEqual((sat_cst.weekday(), sat_cst.hour), (5, 21))
        sat_cdt = datetime.datetime(2027, 7, 11, 2, 0, tzinfo=UTC).astimezone(CHI)
        self.assertEqual((sat_cdt.weekday(), sat_cdt.hour), (5, 21))

    def test_manual_run_always_runs(self):
        self.assertTrue(self.dispatch)
        self.assertTrue(self.gate_runs("", "-0600"))
        self.assertTrue(self.gate_runs("", "-0500"))

    def test_wrong_season_entry_is_skipped(self):
        self.assertFalse(self.gate_runs("0 15 * * 1-6", "-0600"))
        self.assertFalse(self.gate_runs("0 16 * * 1-6", "-0500"))
        self.assertFalse(self.gate_runs("0 2 * * 0,2-6", "-0600"))
        self.assertFalse(self.gate_runs("0 3 * * 0,2-6", "-0500"))


if __name__ == "__main__":
    unittest.main()
