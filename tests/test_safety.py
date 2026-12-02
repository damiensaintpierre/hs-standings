#!/usr/bin/env python3
"""Safety and accuracy rules that do not need the network."""
import datetime
import json
import pathlib
import unittest
from zoneinfo import ZoneInfo

import build_html
import scrape

ROOT = pathlib.Path(__file__).resolve().parents[1]


def entry(wins, losses, games, district="7-5A"):
    rows = []
    for i in range(games):
        result = "W" if i < wins else "L" if i < wins + losses else None
        rows.append(
            {
                "date": "2026-11-%02d" % ((i % 28) + 1),
                "opponent": "Opponent %d" % i,
                "result": result,
                "score": "50-40" if result else None,
            }
        )
    return {"class_district": district, "games": rows, "record": scrape.record(rows)}


class RecordTests(unittest.TestCase):
    def test_only_wins_and_losses_count(self):
        games = [
            {"result": "W"},
            {"result": "L"},
            {"result": "Cancelled"},
            {"result": "P"},
            {"result": None},
            {"result": ""},
            {"result": "Forfeit"},
        ]
        self.assertEqual(scrape.record(games), {"w": 1, "l": 1, "other_results": 3})

    def test_unknown_code_is_kept_on_the_game(self):
        game = {"result": "Forfeit"}
        self.assertEqual(game["result"], "Forfeit")
        self.assertEqual(scrape.record([game])["w"], 0)
        self.assertEqual(scrape.record([game])["l"], 0)


class ResolveTests(unittest.TestCase):
    def test_accepts_a_normal_update(self):
        prev = entry(3, 0, 10)
        new = entry(4, 0, 10)
        chosen, reason, kept = scrape.resolve_team(new, prev)
        self.assertIsNone(reason)
        self.assertFalse(kept)
        self.assertEqual(chosen["record"]["w"], 4)

    def test_empty_schedule_keeps_previous(self):
        prev = entry(3, 0, 10)
        new = {"class_district": "7-5A", "games": [], "record": {"w": 0, "l": 0}}
        chosen, reason, kept = scrape.resolve_team(new, prev)
        self.assertEqual(reason, "empty schedule")
        self.assertTrue(kept)
        self.assertEqual(chosen["record"]["w"], 3)

    def test_sharp_record_drop_keeps_previous(self):
        prev = entry(5, 0, 12)
        new = entry(1, 0, 12)
        chosen, reason, kept = scrape.resolve_team(new, prev)
        self.assertIn("record total dropped", reason)
        self.assertTrue(kept)
        self.assertEqual(chosen, prev)

    def test_small_record_drop_is_allowed(self):
        prev = entry(4, 0, 12)
        new = entry(2, 0, 12)
        chosen, reason, kept = scrape.resolve_team(new, prev)
        self.assertIsNone(reason)
        self.assertFalse(kept)
        self.assertEqual(chosen["record"]["w"], 2)

    def test_schedule_shrink_keeps_previous(self):
        prev = entry(2, 1, 15)
        new = entry(2, 1, 12)
        _, reason, kept = scrape.resolve_team(new, prev)
        self.assertIn("shrank", reason)
        self.assertTrue(kept)

    def test_missing_previous_blocks_a_bad_fetch(self):
        new = {"error": "fetch failed: timed out"}
        chosen, reason, kept = scrape.resolve_team(new, None)
        self.assertIsNone(chosen)
        self.assertFalse(kept)
        self.assertIn("timed out", reason)

    def test_cancelled_and_postponed_do_not_count_as_a_drop(self):
        prev = entry(3, 0, 10)
        new = entry(3, 0, 10)
        new["games"][0]["result"] = "Cancelled"
        new["games"][0]["score"] = None
        new["games"][1]["result"] = "P"
        new["games"][1]["score"] = None
        new["record"] = scrape.record(new["games"])
        chosen, reason, kept = scrape.resolve_team(new, prev)
        self.assertIsNone(reason)
        self.assertFalse(kept)
        self.assertEqual(chosen["record"], {"w": 1, "l": 0, "other_results": 2})


class BuildTests(unittest.TestCase):
    def test_stamp_is_central_time_without_leading_zero(self):
        moment = datetime.datetime(2026, 12, 1, 21, 44, tzinfo=ZoneInfo("America/Chicago"))
        self.assertEqual(build_html.format_stamp(moment), "Dec 1, 2026, 9:44 PM CT")

    def test_opponent_state_split_leaves_local_names_alone(self):
        self.assertEqual(build_html.opp("Harrison Central - MS - 5A"), ("Harrison Central", "MS"))
        self.assertEqual(build_html.opp("Catholic - N.I."), ("Catholic - N.I.", ""))
        self.assertEqual(build_html.opp("A.J. Ellender"), ("A.J. Ellender", ""))

    def test_refuses_a_partial_page(self):
        teams = json.loads((ROOT / "teams.json").read_text())
        raw = {"scraped_at": "2026-12-01T21:44:00-06:00", "season": "2026-27", "boys": {}, "girls": {}}
        page = build_html.transform(raw, teams)
        errors = build_html.validate(raw, teams, page)
        self.assertTrue(errors)
        self.assertTrue(any("mismatch" in error for error in errors))

    def test_scores_and_unknown_results_pass_through(self):
        teams = [
            {"lhsaa_name": "Central Lafourche", "parish": "Lafourche"},
            {"lhsaa_name": "V.B. Glencoe Charter", "parish": "St. Mary"},
        ]
        raw = {
            "scraped_at": "2026-12-01T21:44:00-06:00",
            "season": "2026-27",
            "boys": {
                "Central Lafourche": {
                    "class_district": "7-5A",
                    "record": {"w": 1, "l": 0},
                    "games": [
                        {
                            "date": "2026-11-23",
                            "time": "4:30 PM",
                            "opponent": "A.J. Ellender",
                            "ha": "A",
                            "result": "W",
                            "score": "38-29",
                            "ot": "No",
                            "flag": "T",
                            "tournament": "Thibodaux",
                        },
                        {
                            "date": "2026-11-24",
                            "time": "7:00 PM",
                            "opponent": "Someone",
                            "ha": "H",
                            "result": "Forfeit",
                            "score": None,
                            "ot": "No",
                            "flag": None,
                            "tournament": None,
                        },
                    ],
                },
                "V.B. Glencoe Charter": {
                    "class_district": "6-B",
                    "record": {"w": 0, "l": 1},
                    "games": [
                        {
                            "date": "2026-11-20",
                            "time": "6:00 PM",
                            "opponent": "Centerville",
                            "ha": "H",
                            "result": "L",
                            "score": "40-55",
                            "ot": "Yes",
                            "flag": "D",
                            "tournament": None,
                        }
                    ],
                },
            },
            "girls": {
                "Central Lafourche": {
                    "class_district": "7-5A",
                    "record": {"w": 0, "l": 0},
                    "games": [
                        {
                            "date": "2026-12-01",
                            "time": "7:00 PM",
                            "opponent": "Morgan City",
                            "ha": "H",
                            "result": None,
                            "score": None,
                            "ot": "No",
                            "flag": None,
                            "tournament": None,
                        }
                    ],
                }
            },
        }
        page = build_html.transform(raw, teams)
        self.assertEqual(page["meta"]["updated"], "Dec 1, 2026, 9:44 PM CT")
        boys = {row["n"]: row for row in page["data"]["boys"]}
        self.assertEqual(boys["Central Lafourche"]["g"][0][6], "38-29")
        self.assertEqual(boys["Central Lafourche"]["g"][1][5], "Forfeit")
        self.assertEqual(boys["Central Lafourche"]["w"], 1)
        self.assertEqual(boys["V.B. Glencoe Charter"]["g"][0][7], 1)
        self.assertEqual([row["n"] for row in page["data"]["girls"]], ["Central Lafourche"])
        self.assertEqual(build_html.validate(raw, teams, page), [])

    def test_round_trip_of_approved_standings(self):
        approved_path = pathlib.Path("/home/ubuntu/.cursor/projects/workspace/uploads/standings_0894.json")
        if not approved_path.exists():
            self.skipTest("approved standings fixture is not on this machine")
        approved = json.loads(approved_path.read_text())
        teams = json.loads((ROOT / "teams.json").read_text())
        raw = {"scraped_at": "2026-12-01T21:44:00-06:00", "season": "2026-27", "boys": {}, "girls": {}}
        for gender in ("boys", "girls"):
            for row in approved["data"][gender]:
                games = []
                for game in row["g"]:
                    opponent = game[2] if not game[3] else "%s - %s - HS" % (game[2], game[3])
                    games.append(
                        {
                            "date": game[0],
                            "time": game[1] or None,
                            "opponent": opponent,
                            "ha": game[4] or None,
                            "result": game[5] or None,
                            "score": game[6] or None,
                            "ot": "Yes" if game[7] else "No",
                            "flag": game[8] or None,
                            "tournament": game[9] or None,
                        }
                    )
                raw[gender][row["n"]] = {
                    "class_district": row["c"],
                    "games": games,
                    "record": {"w": row["w"], "l": row["l"], "other_results": 0},
                }
        page = build_html.transform(raw, teams)
        for gender in ("boys", "girls"):
            for row in page["data"][gender]:
                for game in row["g"]:
                    self.assertEqual(game[10], "")
                    del game[10]
        self.assertEqual(page["data"], approved["data"])
        self.assertEqual(page["meta"]["updated"], approved["meta"]["updated"])
        self.assertEqual(build_html.validate(raw, teams, page), [])


class OpponentTests(unittest.TestCase):
    def test_exact_name_only(self):
        unique = {"Thibodaux": "10", "St. James": "11", "Brusly": "12"}
        ambiguous = {"St. James"}
        self.assertEqual(scrape.lookup_opponent_id("Thibodaux", unique, set()), "10")
        self.assertIsNone(scrape.lookup_opponent_id("thibodaux", unique, set()))
        self.assertIsNone(scrape.lookup_opponent_id("Thibodaux High", unique, set()))
        self.assertIsNone(scrape.lookup_opponent_id("St. James", unique, ambiguous))
        self.assertIsNone(scrape.lookup_opponent_id("Harrison Central - MS - MHSAA", unique, set()))
        self.assertEqual(scrape.opponent_kind("Catholic - N.I."), "in_state")
        self.assertEqual(scrape.unique_directory([("1", "Brusly"), ("2", "Brusly"), ("3", "Jesuit")])[0], {"Jesuit": "3"})

    def test_record_is_attached_and_not_guessed(self):
        teams = [{"lhsaa_name": "Central Lafourche", "parish": "Lafourche"}]
        raw = {
            "scraped_at": "2026-12-01T21:44:00-06:00",
            "season": "2026-27",
            "boys": {
                "Central Lafourche": {
                    "class_district": "7-5A",
                    "record": {"w": 1, "l": 0},
                    "games": [
                        {"date": "2026-11-24", "time": "7:00 PM", "opponent": "Thibodaux", "ha": "A", "result": "W", "score": "60-50", "ot": "No", "flag": None, "tournament": None},
                        {"date": "2026-11-25", "time": "2:00 PM", "opponent": "Harrison Central - MS - MHSAA", "ha": "A", "result": None, "score": None, "ot": "No", "flag": "T", "tournament": "Event"},
                        {"date": "2026-11-26", "time": "7:00 PM", "opponent": "Not A School", "ha": "H", "result": None, "score": None, "ot": "No", "flag": None, "tournament": None},
                    ],
                }
            },
            "girls": {},
            "opponent_records": {"boys": {"Thibodaux": {"w": 2, "l": 2}}, "girls": {}},
        }
        page = build_html.transform(raw, teams)
        games = page["data"]["boys"][0]["g"]
        self.assertEqual(games[0][2], "Thibodaux")
        self.assertEqual(games[0][10], "2-2")
        self.assertEqual(games[1][2], "Harrison Central")
        self.assertEqual(games[1][3], "MS")
        self.assertEqual(games[1][10], "")
        self.assertEqual(games[2][10], "")
        matched, unmatched, out_of_state = build_html.opponent_report(raw)
        self.assertEqual(matched["boys"], ["Thibodaux"])
        self.assertEqual(unmatched["boys"], ["Not A School"])
        self.assertEqual(out_of_state["boys"], ["Harrison Central - MS - MHSAA"])

    def test_bad_opponent_fetch_keeps_previous_count(self):
        previous = {"w": 5, "l": 1, "school_id": "9"}
        chosen, note = scrape.accept_opponent_record({"error": "timed out"}, previous)
        self.assertEqual(chosen["w"], 5)
        self.assertIn("kept previous", note)
        kept = {"w": 1, "l": 0, "school_id": "9"}
        dropped, note = scrape.accept_opponent_record(
            {"class_district": "8-4A", "games": [], "record": {"w": 0, "l": 0}, "school_id": "9"},
            kept,
        )
        self.assertEqual(dropped, kept)
        self.assertIn("empty", note)


class PageSourceTests(unittest.TestCase):
    def test_script_and_copy_are_unchanged(self):
        template = (ROOT / "template.html").read_text()
        script = template.split("<script>", 1)[1].split("</script>", 1)[0]
        self.assertIn('if(r==="Cancelled")return "Cancelled"', script)
        self.assertIn('if(r==="P")return "Postponed"', script)
        self.assertIn('if(d<TODAY)return "pending"', script)
        self.assertIn('America/Chicago', script)
        self.assertIn('name="robots" content="noindex,nofollow"', template)
        self.assertIn("V.B. Glencoe Charter", template)
        self.assertIn('.orec{color:var(--muted)', template)
        self.assertIn("min-width:0", template)
        robots = (ROOT / "robots.txt").read_text()
        self.assertIn("Disallow: /", robots)


if __name__ == "__main__":
    unittest.main()
