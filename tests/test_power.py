#!/usr/bin/env python3
"""Power-rating parsing, fallback, and LHSAA bracket pairing rules. No network."""
import json
import pathlib
import unittest

import build_html
import power

ROOT = pathlib.Path(__file__).resolve().parents[1]


def page(gender="boys", season=2027, drop=None, tweak=None):
    parts = ['<section class="lvay-w-layout" data-sport="%s_basketball" data-season="%d" data-archive="0">' % (gender, season)]
    for d_i, division in enumerate(power.DIVISIONS):
        if division == drop:
            continue
        n = 22 if division.startswith("Class") else 30
        rows = []
        for i in range(1, n + 1):
            name = "%s Team %d" % (division, i)
            rows.append(
                '<tr><td>%d</td><td><a href="x">%s</a></td><td>5A</td><td>1-0</td><td>1</td><td>%.2f</td><td>1.00</td></tr>'
                % (i, name, 50 - i)
            )
        body = "".join(rows)
        if tweak:
            body = tweak(division, body)
        parts.append(
            '<details><summary><i>&rsaquo;</i>%s</summary><div class="lvay-w-table"><table><thead><tr><th>#</th>'
            "<th>Team</th><th>Class</th><th>Record</th><th>GP</th><th>PR</th><th>SF</th></tr></thead><tbody>%s</tbody></table></div></details>"
            % (division, body)
        )
    return "".join(parts) + "</section>"


class ParseTests(unittest.TestCase):
    def test_parses_every_division(self):
        out = power.parse_power_page(page(), "boys")
        self.assertEqual(list(out), power.DIVISIONS)
        self.assertEqual(out["Class B"][0]["team"], "Class B Team 1")
        self.assertEqual(out["Non-Select Division I"][7]["rank"], 8)

    def test_rejects_other_gender_or_season(self):
        with self.assertRaises(ValueError):
            power.parse_power_page(page("girls"), "boys")
        with self.assertRaises(ValueError):
            power.parse_power_page(page(season=2026), "boys")

    def test_rejects_missing_division(self):
        with self.assertRaises(ValueError):
            power.parse_power_page(page(drop="Select Division III"), "boys")

    def test_rejects_rank_gap(self):
        def tweak(division, body):
            return body.replace("<td>3</td>", "<td>4</td>", 1) if division == "Class C" else body

        with self.assertRaises(ValueError):
            power.parse_power_page(page(tweak=tweak), "boys")

    def test_exact_name_match_only(self):
        out = power.parse_power_page(page(), "boys")
        self.assertIsNone(power.locate(out, "class b team 1")[0])
        self.assertEqual(power.locate(out, "Class B Team 1")[0], "Class B")


class FallbackTests(unittest.TestCase):
    def good(self, gender):
        return page(gender)

    def bad(self, gender):
        raise OSError("timed out")

    def test_fresh_fetch(self):
        data, notes = power.refresh_power({}, {}, fetcher=self.good)
        self.assertEqual(notes, [])
        self.assertFalse(data["boys"]["kept"])
        self.assertEqual(len(data["girls"]["divisions"]), 10)

    def test_failure_keeps_previous(self):
        first, _ = power.refresh_power({}, {}, fetcher=self.good)
        data, notes = power.refresh_power(first, {}, fetcher=self.bad)
        self.assertTrue(data["boys"]["kept"])
        self.assertEqual(data["boys"]["divisions"], first["boys"]["divisions"])
        self.assertEqual(data["boys"]["fetched_at"], first["boys"]["fetched_at"])
        self.assertEqual(len(notes), 2)

    def test_failure_without_previous_is_empty_not_crash(self):
        data, notes = power.refresh_power(None, {}, fetcher=self.bad)
        self.assertEqual(data["boys"]["divisions"], {})
        self.assertTrue(notes)

    def test_bad_page_keeps_previous(self):
        first, _ = power.refresh_power({}, {}, fetcher=self.good)
        data, _ = power.refresh_power(first, {}, fetcher=lambda g: "<html>maintenance</html>")
        self.assertTrue(data["girls"]["kept"])


def rows(n):
    return [{"rank": i, "team": "S%d" % i, "pr": "%.2f" % (50 - i)} for i in range(1, n + 1)]


class BracketTests(unittest.TestCase):
    def test_layout_matches_2026_official_brackets(self):
        top, bot, byes = power.bracket_layout("Non-Select Division I")
        self.assertEqual(top, [1, (16, 17), (9, 24), (8, 25), (5, 28), (12, 21), (13, 20), 4])
        self.assertEqual(bot, [3, (14, 19), (11, 22), (6, 27), (7, 26), (10, 23), (15, 18), 2])
        self.assertEqual(byes, {1, 2, 3, 4})
        top, bot, byes = power.bracket_layout("Select Division II")
        self.assertEqual(top, [1, (16, 17), (9, 24), 8, 5, (12, 21), (13, 20), 4])
        self.assertEqual(bot, [3, (14, 19), (11, 22), 6, 7, (10, 23), (15, 18), 2])
        self.assertEqual(byes, set(range(1, 9)))
        top, bot, byes = power.bracket_layout("Class B")
        self.assertEqual(top, [1, (16, 17), 9, 8, 5, 12, (13, 20), 4])
        self.assertEqual(bot, [3, (14, 19), 11, 6, 7, 10, (15, 18), 2])
        self.assertEqual(byes, set(range(1, 13)))

    def test_bracket_sizes(self):
        self.assertEqual(power.BRACKET_SIZE["Non-Select Division IV"], 28)
        self.assertEqual(power.BRACKET_SIZE["Select Division I"], 24)
        self.assertEqual(power.BRACKET_SIZE["Class B"], 20)
        self.assertEqual(power.BRACKET_SIZE["Class C"], 20)

    def opp(self, division, seed, n=44):
        p = power.project(division, seed, rows(n))
        return p["status"], (p.get("opponent") or {}).get("seed")

    def test_non_select_first_round(self):
        d = "Non-Select Division II"
        self.assertEqual(self.opp(d, 16), ("home", 17))
        self.assertEqual(self.opp(d, 17), ("away", 16))
        self.assertEqual(self.opp(d, 8), ("home", 25))
        self.assertEqual(self.opp(d, 25), ("away", 8))
        self.assertEqual(self.opp(d, 27), ("away", 6))
        self.assertEqual(self.opp(d, 28), ("away", 5))
        self.assertEqual(self.opp(d, 5), ("home", 28))

    def test_byes_play_regional_winner(self):
        def plays(division, seed):
            p = power.project(division, seed, rows(44))
            self.assertEqual(p["status"], "bye")
            return [o["seed"] for o in p["plays"]]

        self.assertEqual(plays("Non-Select Division I", 1), [16, 17])
        self.assertEqual(plays("Non-Select Division I", 2), [15, 18])
        self.assertEqual(plays("Non-Select Division I", 3), [14, 19])
        self.assertEqual(plays("Non-Select Division I", 4), [13, 20])
        self.assertEqual(plays("Select Division IV", 8), [9, 24])
        self.assertEqual(plays("Select Division IV", 5), [12, 21])
        self.assertEqual(plays("Select Division IV", 6), [11, 22])
        self.assertEqual(plays("Select Division IV", 7), [10, 23])
        self.assertEqual(plays("Class B", 9), [8])
        self.assertEqual(plays("Class B", 12), [5])
        self.assertEqual(plays("Class C", 10), [7])

    def test_select_and_class_b_cutoffs(self):
        self.assertEqual(power.project("Select Division II", 24, rows(37))["status"], "away")
        self.assertEqual(power.project("Select Division II", 25, rows(37))["status"], "out")
        self.assertEqual(power.project("Class B", 20, rows(30))["status"], "away")
        self.assertEqual(power.project("Class B", 21, rows(30))["status"], "out")
        self.assertEqual(power.project("Non-Select Division I", 28, rows(36))["status"], "away")
        self.assertEqual(power.project("Non-Select Division I", 29, rows(36))["status"], "out")

    def test_every_seed_is_placed_once(self):
        for division, size in power.BRACKET_SIZE.items():
            placed = [power.project(division, s, rows(size))["status"] for s in range(1, size + 1)]
            self.assertNotIn(None, placed)


class PageTests(unittest.TestCase):
    def test_built_page_keeps_safety_markers_and_credit(self):
        html = (ROOT / "index.html").read_text()
        self.assertIn('name="robots" content="noindex,nofollow"', html)
        self.assertIn("Source: LHSAA", html)
        self.assertIn("Louisiana vs. All Y", html)
        self.assertIn("If Playoffs Started Today", html)
        self.assertIn("Disallow: /", (ROOT / "robots.txt").read_text())

    def test_page_data_has_power_for_tracked_teams(self):
        raw = json.loads((ROOT / "data" / "raw_all.json").read_text())
        if "power_ratings" not in raw:
            self.skipTest("no power ratings stored yet")
        teams = json.loads((ROOT / "teams.json").read_text())
        built = build_html.transform(raw, teams)
        for gender in ("boys", "girls"):
            names = [r["n"] for r in built["data"][gender]]
            self.assertEqual(sorted(built["power"][gender]["teams"]), sorted(names))


if __name__ == "__main__":
    unittest.main()
