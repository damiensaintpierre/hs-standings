#!/usr/bin/env python3
"""Power ratings from Louisiana vs. All Y'all and LHSAA "If Playoffs Started Today" projections.

Power ratings: https://louisianavsallyall.com/{boys,girls}-basketball/power-ratings/?season=2027
Each page is server-rendered HTML with one table per LHSAA playoff division:
Non-Select Division I-IV, Select Division I-IV, Class B, Class C. Columns are
#, Team, Class, Record, GP, PR, SF. The plain URL (no season) serves the same
2026-27 tables, but on Dec 17, 2026 it briefly served a stale cached copy, so
the season is requested explicitly.

Bracket rules (LHSAA Bylaw 11.7.1, 2026-27: Non-Select I-IV seeded 1-28,
Select I-IV seeded 1-24, Class B and Class C seeded 1-20). Pairings and byes
were read from the official 2026 LHSAA boys' and girls' playoff bracket PDFs
on lhsaa.org; all 20 brackets (10 boys, 10 girls) use the same layout:

  32-slot bracket, top to bottom (a missing seed number is a bye):
  Non-Select (28 teams, byes for 1-4):
    1 | 16-17 | 9-24 | 8-25 | 5-28 | 12-21 | 13-20 | 4 || 3 | 14-19 | 11-22 | 6-27 | 7-26 | 10-23 | 15-18 | 2
  Select (24 teams, byes for 1-8):
    1 | 16-17 | 9-24 | 8 | 5 | 12-21 | 13-20 | 4 || 3 | 14-19 | 11-22 | 6 | 7 | 10-23 | 15-18 | 2
  Class B / Class C (20 teams, byes for 1-12):
    1 | 16-17 | 9 | 8 | 5 | 12 | 13-20 | 4 || 3 | 14-19 | 11 | 6 | 7 | 10 | 15-18 | 2

  Regional round: 1 vs winner(16/17); winner(9/24) vs winner(8/25);
  winner(5/28) vs winner(12/21); winner(13/20) vs 4; and the same pattern in
  the bottom half with 3 and 2.

Home team: the 2026 brackets mark the higher seed as home in almost every
bi-district game, with a few exceptions, so Home/Away here is "higher seed".
"""
import datetime
import html
import re
import urllib.request

SEASON = 2027
URLS = {
    "boys": "https://louisianavsallyall.com/boys-basketball/power-ratings/?season=%d" % SEASON,
    "girls": "https://louisianavsallyall.com/girls-basketball/power-ratings/?season=%d" % SEASON,
}
UA = {"User-Agent": "Mozilla/5.0 (CoachD-standings; contact via site owner)"}
DIVISIONS = [
    "Non-Select Division I",
    "Non-Select Division II",
    "Non-Select Division III",
    "Non-Select Division IV",
    "Select Division I",
    "Select Division II",
    "Select Division III",
    "Select Division IV",
    "Class B",
    "Class C",
]
MIN_ROWS = {"Class B": 15, "Class C": 15}
DEFAULT_MIN_ROWS = 20
SOURCE_LABEL = "Louisiana vs. All Y'all"

BRACKET_SIZE = {
    "Non-Select Division I": 28,
    "Non-Select Division II": 28,
    "Non-Select Division III": 28,
    "Non-Select Division IV": 28,
    "Select Division I": 24,
    "Select Division II": 24,
    "Select Division III": 24,
    "Select Division IV": 24,
    "Class B": 20,
    "Class C": 20,
}

# Each half is 8 slots in bracket order. A slot is one seed (bye) or a first-round pair.
_TOP_PAIRS = [(16, 17), (9, 24), (8, 25), (5, 28), (12, 21), (13, 20)]
_BOT_PAIRS = [(14, 19), (11, 22), (6, 27), (7, 26), (10, 23), (15, 18)]


def _half(bye_seed, pairs, byes):
    return [bye_seed] + [p if min(p) not in byes else min(p) for p in pairs]


def bracket_layout(division):
    size = BRACKET_SIZE[division]
    if size == 28:
        byes = {1, 2, 3, 4}
    elif size == 24:
        byes = set(range(1, 9))
    else:
        byes = set(range(1, 13))
    top = [1] + [p if p[0] not in byes else p[0] for p in _TOP_PAIRS] + [4]
    bot = [3] + [p if p[0] not in byes else p[0] for p in _BOT_PAIRS] + [2]
    seeds = []
    for slot in top + bot:
        seeds.extend(slot if isinstance(slot, tuple) else (slot,))
    if sorted(seeds) != list(range(1, size + 1)):
        raise ValueError("bracket layout for %s does not hold seeds 1-%d" % (division, size))
    return top, bot, byes


def _clean(x):
    text = re.sub(r"<[^>]+>", " ", x)
    return re.sub(r"\s+", " ", html.unescape(text)).replace("\xa0", " ").strip()


def parse_power_page(page, gender):
    """Return {division: [ {rank, team, class, record, gp, pr, sf}, ... ]}."""
    marker = 'data-sport="%s_basketball"' % gender
    if marker not in page:
        raise ValueError("page is not the %s basketball power ratings page" % gender)
    season = re.search(r'data-sport="%s_basketball" data-season="(\d+)"' % gender, page)
    if not season or int(season.group(1)) != SEASON:
        raise ValueError("power ratings page is not season %d (found %s)" % (SEASON, season.group(1) if season else None))
    out = {}
    parts = re.split(r"<summary>\s*<i>[^<]*</i>\s*([^<]+?)\s*</summary>", page)
    for i in range(1, len(parts) - 1, 2):
        division = _clean(parts[i])
        if division not in DIVISIONS or division in out:
            continue
        table = re.search(r"<table.*?</table>", parts[i + 1], re.S)
        if not table:
            continue
        rows = []
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", table.group(0), re.S):
            cells = [_clean(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
            if len(cells) != 7:
                continue
            try:
                rows.append(
                    {
                        "rank": int(cells[0]),
                        "team": cells[1],
                        "class": cells[2],
                        "record": cells[3],
                        "gp": int(cells[4]),
                        "pr": cells[5],
                        "sf": cells[6],
                    }
                )
            except ValueError:
                raise ValueError("%s: unreadable row %r" % (division, cells))
        out[division] = rows
    missing = [d for d in DIVISIONS if d not in out]
    if missing:
        raise ValueError("missing division tables: %s" % ", ".join(missing))
    for division, rows in out.items():
        if len(rows) < MIN_ROWS.get(division, DEFAULT_MIN_ROWS):
            raise ValueError("%s has only %d teams" % (division, len(rows)))
        if [r["rank"] for r in rows] != list(range(1, len(rows) + 1)):
            raise ValueError("%s ranks are not 1..%d in order" % (division, len(rows)))
        names = [r["team"] for r in rows]
        if len(set(names)) != len(names):
            raise ValueError("%s lists a team twice" % division)
        for r in rows:
            float(r["pr"])
    # A team belongs to one playoff division only.
    seen = {}
    for division, rows in out.items():
        for r in rows:
            if r["team"] in seen:
                raise ValueError("%s appears in %s and %s" % (r["team"], seen[r["team"]], division))
            seen[r["team"]] = division
    return out


def fetch_power(gender):
    req = urllib.request.Request(URLS[gender], headers=UA)
    err = None
    for _ in range(3):
        try:
            with urllib.request.urlopen(req, timeout=40) as resp:
                return resp.read().decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001
            err = e
    raise err


def usable_previous(prev):
    if not isinstance(prev, dict):
        return False
    divs = prev.get("divisions")
    return isinstance(divs, dict) and all(divs.get(d) for d in DIVISIONS)


def refresh_power(previous, tracked, fetcher=fetch_power, now=None):
    """Fetch both genders. On failure keep the previous copy. Never raises.

    tracked: {gender: [school names]} used only to report matches.
    Returns (power dict, notes list).
    """
    previous = previous if isinstance(previous, dict) else {}
    stamp = (now or datetime.datetime.now().astimezone()).isoformat(timespec="seconds")
    result = {"source": SOURCE_LABEL, "season": SEASON, "boys": None, "girls": None}
    notes = []
    for gender in ("boys", "girls"):
        prev = previous.get(gender)
        try:
            divisions = parse_power_page(fetcher(gender), gender)
            entry = {"fetched_at": stamp, "url": URLS[gender], "kept": False, "divisions": divisions}
        except Exception as e:  # noqa: BLE001 - power ratings must never break the LHSAA update
            if usable_previous(prev):
                entry = dict(prev)
                entry["kept"] = True
                entry["note"] = "fetch failed: %s; kept ratings from %s" % (e, prev.get("fetched_at"))
            else:
                entry = {"fetched_at": None, "url": URLS[gender], "kept": False, "divisions": {}, "note": "unavailable: %s" % e}
            notes.append("%s power ratings: %s" % (gender, entry["note"]))
        result[gender] = entry
    return result, notes


def locate(divisions, name):
    """Exact team-name match only. Returns (division, row) or (None, None)."""
    for division, rows in (divisions or {}).items():
        for row in rows:
            if row["team"] == name:
                return division, row
    return None, None


def _team(rows_by_seed, seed):
    row = rows_by_seed.get(seed)
    if not row:
        return {"seed": seed, "team": None, "pr": None}
    return {"seed": seed, "team": row["team"], "pr": row["pr"]}


def project(division, seed, rows):
    """Projection for one seed in a division. rows: the division table."""
    size = BRACKET_SIZE[division]
    rows_by_seed = {r["rank"]: r for r in rows}
    if seed > size:
        return {"status": "out", "size": size, "cutoff": size}
    top, bot, byes = bracket_layout(division)
    halves = [top, bot]
    for half in halves:
        # regional groups: slot0 vs slot1; (slot2, slot3); (slot4, slot5); slot6 vs slot7
        groups = [(0, 1), (2, 3), (4, 5), (6, 7)]
        for gi, (a, b) in enumerate(groups):
            for side, other in ((a, b), (b, a)):
                slot = half[side]
                if isinstance(slot, tuple) and seed in slot:
                    opp = slot[1] if slot[0] == seed else slot[0]
                    return {
                        "status": "home" if seed < opp else "away",
                        "size": size,
                        "opponent": _team(rows_by_seed, opp),
                    }
                if slot == seed:
                    partner = half[other]
                    if isinstance(partner, tuple):
                        plays = [_team(rows_by_seed, partner[0]), _team(rows_by_seed, partner[1])]
                    else:
                        plays = [_team(rows_by_seed, partner)]
                    return {"status": "bye", "size": size, "plays": plays}
    raise ValueError("seed %d not placed in %s" % (seed, division))


def build_power_view(power, gender, team_names):
    """Compact per-team data for the page."""
    entry = (power or {}).get(gender) or {}
    divisions = entry.get("divisions") or {}
    teams = {}
    for name in team_names:
        division, row = locate(divisions, name)
        if not row:
            teams[name] = None
            continue
        proj = project(division, row["rank"], divisions[division])
        teams[name] = {
            "div": division,
            "rank": row["rank"],
            "pr": row["pr"],
            "of": len(divisions[division]),
            "rec": row["record"],
            "gp": row["gp"],
            "proj": proj,
        }
    return {
        "fetched_at": entry.get("fetched_at"),
        "kept": bool(entry.get("kept")),
        "available": bool(divisions),
        "teams": teams,
        "sizes": {d: BRACKET_SIZE[d] for d in DIVISIONS},
        "counts": {d: len(divisions.get(d) or []) for d in DIVISIONS},
    }
