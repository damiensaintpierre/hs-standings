#!/usr/bin/env python3
"""Pull area basketball schedules from LHSAA and write data/raw_all.json.

POST https://www.lhsaaonline.org/pr/bbpr/admin/ReportSchedule.asp?p=1&bb=1
(boys) or bb=2 (girls). yr=1 is the current 2026-27 season. n is the school
id from that gender's search dropdown (boys and girls ids differ). GET of the
report URL does not return the schedule.

About 45 requests: two dropdown pages plus one POST per team that LHSAA lists
(22 boys, 21 girls). V.B. Glencoe Charter is not on the girls list. Requests
are spaced about 0.7s apart.

Safety: a team whose fetch fails, whose schedule comes back empty, or whose
counted record (W+L) or game count drops by 3 or more keeps its previous
entry. If that would leave a team out, or if nothing could be refreshed, the
file is not written and the process exits 2 so the published page stays as it
was. If some teams were kept and the page is still complete, the file is
written and the process exits 1 so the run is visible as a failure.
"""
import datetime
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://www.lhsaaonline.org/pr/bbpr/admin/"
UA = {"User-Agent": "Mozilla/5.0 (CoachD-standings; contact via site owner)"}
GENDER = {
    "boys": (1, "SearchBoysBasketballSchedule.asp"),
    "girls": (2, "SearchGirlsBasketballSchedule.asp"),
}
# LHSAA's girls basketball dropdown does not list this school.
GIRLS_NOT_LISTED = {"V.B. Glencoe Charter"}
SEASON_YEAR = 1  # LHSAA yr=1 == 2026-27. Bump with SEASON_LABEL next season.
SEASON_LABEL = "2026-27"
MIN_DROPDOWN = 100
PAUSE_SECONDS = 0.7
SHARP_DROP = 3
ROOT = os.path.dirname(os.path.abspath(__file__))


def http(url, data=None):
    payload = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=payload, headers=UA)
    err = None
    for _ in range(3):
        try:
            with urllib.request.urlopen(req, timeout=40) as resp:
                return resp.read().decode("cp1252", "replace")
        except Exception as e:  # noqa: BLE001 - retry any transport or HTTP error
            err = e
            time.sleep(2)
    raise err


def clean(x):
    text = re.sub(r"<[^>]+>", " ", x)
    text = re.sub(r"\s+", " ", text)
    return html.unescape(text).replace("\xa0", " ").strip()


def school_ids(gender):
    page = http(BASE + GENDER[gender][1])
    start = page.find('<select size="1" name="n">')
    end = page.find("</select>", start)
    if start < 0 or end < 0:
        raise ValueError("school dropdown missing from the %s search page" % gender)
    found = {
        html.unescape(name): sid
        for sid, name in re.findall(r"<option value='(\d+)'>([^<]*)", page[start:end])
    }
    if len(found) < MIN_DROPDOWN:
        raise ValueError("school dropdown for %s looks wrong (%d names)" % (gender, len(found)))
    return found


def fetch_schedule(gender, sid, yr=SEASON_YEAR):
    page = http(
        BASE + "ReportSchedule.asp?p=1&bb=%d" % GENDER[gender][0],
        dict(yr=yr, resultdate="", n=sid, h="", d="", f="", s="", paging="", n1="", d1=""),
    )
    games = []
    for row in re.findall(r'<tr>\s*<td width="5" height="28".*?</tr>', page, re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        if len(cells) < 13:
            continue
        c = [clean(x) for x in cells]
        # 0 #, 1 school, 2 class, 3 date, 4 opponent, 5 opp class, 6 D/T,
        # 7 tournament, 8 game#, 9 H/A, 10 W/L, 11 OT, 12 score
        found_date = re.search(r"(\d+/\d+/\d{4})", c[3])
        if not found_date:
            raise ValueError("game row has no date: %r" % (c[3],))
        clock = re.search(r"(\d+:\d+):\d+ ([AP]M)", c[3])
        day = datetime.datetime.strptime(found_date.group(1), "%m/%d/%Y").strftime("%Y-%m-%d")
        score = re.match(r"(\d+)-(\d+)", c[12])
        games.append(
            dict(
                date=day,
                time=(clock.group(1) + " " + clock.group(2)) if clock else None,
                dow=c[3].split()[-1],
                opponent=c[4],
                opp_class=c[5] or None,
                flag=c[6] or None,
                tournament=c[7] or None,
                ha=c[9] or None,
                result=c[10] or None,
                ot=c[11],
                score=c[12] or None,
                pts_for=int(score.group(1)) if score else None,
                pts_against=int(score.group(2)) if score else None,
                raw=c,
            )
        )
    header = re.search(r"Basketball Schedule\W+(\d{4})\W+(.*?)\(([^)]*)\)", clean(page))
    return dict(class_district=header.group(3) if header else None, games=games, html_len=len(page))


def record(games):
    """Count only W and L. Cancelled, P (postponed), blanks, and unknown codes do not count."""
    wins = sum(1 for g in games if g.get("result") == "W")
    losses = sum(1 for g in games if g.get("result") == "L")
    other = [g for g in games if g.get("result") not in ("W", "L", None, "")]
    return dict(w=wins, l=losses, other_results=len(other))


def usable(entry):
    if not isinstance(entry, dict) or "error" in entry:
        return False
    games = entry.get("games")
    if not isinstance(games, list) or not games:
        return False
    if not entry.get("class_district"):
        return False
    rec = entry.get("record") or {}
    return isinstance(rec.get("w"), int) and isinstance(rec.get("l"), int)


def problem_with(new, prev):
    """Return None when the new scrape is safe to publish for this team."""
    if not isinstance(new, dict):
        return "no data"
    if new.get("error"):
        return new["error"]
    games = new.get("games")
    if not isinstance(games, list) or not games:
        return "empty schedule"
    if not new.get("class_district"):
        return "missing class/district"
    rec = new.get("record") or {}
    if not isinstance(rec.get("w"), int) or not isinstance(rec.get("l"), int):
        return "missing record"
    for game in games:
        if not game.get("date") or not game.get("opponent"):
            return "game row missing date or opponent"
        result = game.get("result") or ""
        if len(result) > 24:
            return "result text looks wrong"
    if usable(prev):
        previous_games = prev["games"]
        if len(previous_games) - len(games) >= SHARP_DROP:
            return "schedule shrank from %d to %d games" % (len(previous_games), len(games))
        previous_total = prev["record"]["w"] + prev["record"]["l"]
        new_total = rec["w"] + rec["l"]
        if previous_total - new_total >= SHARP_DROP:
            return "record total dropped from %d to %d" % (previous_total, new_total)
    return None


def resolve_team(new, prev):
    """Return (entry or None, reason or None, kept_previous)."""
    reason = problem_with(new, prev)
    if reason is None:
        return new, None, False
    if usable(prev):
        return prev, reason, True
    return None, reason, False


def load_previous(path):
    if not os.path.exists(path):
        return {"boys": {}, "girls": {}}
    with open(path) as handle:
        data = json.load(handle)
    data.setdefault("boys", {})
    data.setdefault("girls", {})
    return data


def atomic_write(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as handle:
        json.dump(obj, handle, indent=1)
    os.replace(tmp, path)


def pull_team(gender, sid):
    try:
        fetched = fetch_schedule(gender, sid)
    except Exception as e:  # noqa: BLE001 - one school must not abort the run
        return {"error": "fetch failed: %s" % e}
    fetched["school_id"] = sid
    fetched["record"] = record(fetched.get("games") or [])
    return fetched


def main():
    os.chdir(ROOT)
    with open("teams.json") as handle:
        teams = json.load(handle)
    out_dir = "data"
    os.makedirs(out_dir, exist_ok=True)
    raw_path = os.path.join(out_dir, "raw_all.json")
    previous = load_previous(raw_path)
    scraped_at = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    result = {
        "scraped_at": scraped_at,
        "season": SEASON_LABEL,
        "source": "LHSAA (lhsaaonline.org)",
        "boys": {},
        "girls": {},
    }
    problems = []
    blocking = []
    fresh = 0

    for gender in ("boys", "girls"):
        try:
            ids = school_ids(gender)
            dropdown_error = None
            print("%s dropdown: %d schools" % (gender, len(ids)), flush=True)
        except Exception as e:  # noqa: BLE001
            ids = None
            dropdown_error = str(e)
            print("%s dropdown FAILED: %s" % (gender, dropdown_error), flush=True)
        for team in teams:
            name = team["lhsaa_name"]
            prev = previous.get(gender, {}).get(name)
            if gender == "girls" and name in GIRLS_NOT_LISTED and ids is not None and name not in ids:
                print("girls %s: not on the LHSAA girls list (expected)" % name, flush=True)
                continue
            if ids is None:
                new = {"error": "dropdown unavailable: %s" % dropdown_error}
            elif name not in ids:
                new = {"error": "not in the %s dropdown" % gender}
            else:
                new = pull_team(gender, ids[name])
                time.sleep(PAUSE_SECONDS)
            entry, reason, kept = resolve_team(new, prev)
            label = "%s %s" % (gender, name)
            if entry is None:
                blocking.append("%s: %s" % (label, reason))
                print("BLOCK %s: %s" % (label, reason), flush=True)
                continue
            result[gender][name] = entry
            if kept:
                problems.append("%s: %s — kept previous data" % (label, reason))
                print("KEEP %s: %s" % (label, reason), flush=True)
            else:
                fresh += 1
                rec = entry["record"]
                print(
                    "ok   %s %d-%d %d games %s" % (label, rec["w"], rec["l"], len(entry["games"]), entry["class_district"]),
                    flush=True,
                )

    status = {
        "scraped_at": scraped_at,
        "fresh": fresh,
        "kept": problems,
        "blocking": blocking,
    }
    if blocking or fresh == 0:
        status["exit"] = 2
        atomic_write(os.path.join(out_dir, "scrape_status.json"), status)
        print("REFUSING TO PUBLISH. Previous page left unchanged.", flush=True)
        for line in blocking:
            print("  %s" % line, flush=True)
        if fresh == 0 and not blocking:
            print("  no team could be refreshed", flush=True)
        return 2

    result["problems"] = problems
    atomic_write(raw_path, result)
    status["exit"] = 1 if problems else 0
    atomic_write(os.path.join(out_dir, "scrape_status.json"), status)
    print("wrote %s (%d teams refreshed, %d kept)" % (raw_path, fresh, len(problems)), flush=True)
    return status["exit"]


if __name__ == "__main__":
    sys.exit(main())
