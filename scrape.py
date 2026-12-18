#!/usr/bin/env python3
"""Pull area basketball schedules from LHSAA and write data/raw_all.json.

POST https://www.lhsaaonline.org/pr/bbpr/admin/ReportSchedule.asp?p=1&bb=1
(boys) or bb=2 (girls). yr=1 is the current 2026-27 season. n is the school
id from that gender's search dropdown (boys and girls ids differ). GET of the
report URL does not return the schedule.

About 45 requests cover the tracked schools: two dropdown pages plus one POST
per team LHSAA lists (22 boys, 21 girls). V.B. Glencoe Charter is not on the
girls list. Those requests are spaced about 0.7s apart.

Opponents outside that set get a record only when the schedule name matches
one LHSAA school list entry exactly, for the same gender. Each school id is
fetched once per run, with a shorter pause, and the extra fetches stop at a
cap so the weekly job stays well inside the workflow limit. Out-of-state and
unmatched names are left blank.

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

import power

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
OPPONENT_PAUSE = 0.5
OPPONENT_CAP = 320
SHARP_DROP = 3
ROOT = os.path.dirname(os.path.abspath(__file__))
DIRECTORY_PATH = os.path.join(ROOT, "lhsaa_directory.json")
OUT_OF_STATE_RE = re.compile(r"^(.*?) - ([A-Z]{2}) - \S+$")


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


def load_school_list(gender):
    """Return [(school id, exact LHSAA name), ...] from that gender's dropdown."""
    page = http(BASE + GENDER[gender][1])
    start = page.find('<select size="1" name="n">')
    end = page.find("</select>", start)
    if start < 0 or end < 0:
        raise ValueError("school dropdown missing from the %s search page" % gender)
    options = [
        (sid, html.unescape(name))
        for sid, name in re.findall(r"<option value='(\d+)'>([^<]*)", page[start:end])
    ]
    if len(options) < MIN_DROPDOWN:
        raise ValueError("school dropdown for %s looks wrong (%d names)" % (gender, len(options)))
    return options


def unique_directory(options):
    """Map a name to one id. A repeated name is ambiguous and is not used."""
    counts = {}
    first = {}
    for sid, name in options:
        counts[name] = counts.get(name, 0) + 1
        first.setdefault(name, sid)
    unique = {name: sid for name, sid in first.items() if counts[name] == 1}
    ambiguous = {name for name, count in counts.items() if count > 1}
    return unique, ambiguous


def school_ids(gender):
    unique, _ambiguous = unique_directory(load_school_list(gender))
    return unique


def opponent_kind(name):
    """Out-of-state schools are named like 'Harrison Central - MS - MHSAA'."""
    match = OUT_OF_STATE_RE.match(name or "")
    if match and match.group(2) != "LA":
        return "out_of_state"
    return "in_state"


def lookup_opponent_id(name, unique, ambiguous):
    """Exact LHSAA list name only. No case folding and no partial matches."""
    if opponent_kind(name) != "in_state":
        return None
    if not unique or name in ambiguous or name not in unique:
        return None
    return unique[name]


def directory_from_file(path):
    """Read lhsaa_directory.json into per-gender unique and ambiguous maps."""
    if not os.path.exists(path):
        return {}, {}
    with open(path) as handle:
        data = json.load(handle)
    unique, ambiguous = {}, {}
    for gender in ("boys", "girls"):
        options = [(str(row["id"]), row["name"]) for row in data.get(gender) or [] if row.get("name") and row.get("id")]
        unique[gender], ambiguous[gender] = unique_directory(options)
    return unique, ambiguous


def write_directory(path, lists):
    payload = {"source": "LHSAA school list (exact names, by gender)", "boys": [], "girls": []}
    for gender, options in lists.items():
        payload[gender] = [{"id": sid, "name": name} for sid, name in options]
    atomic_write(path, payload)


def opponent_names(entries):
    names = []
    seen = set()
    for entry in entries.values():
        for game in entry.get("games") or []:
            name = game.get("opponent") or ""
            if name and name not in seen:
                seen.add(name)
                names.append(name)
    return names


def stored_record(entry):
    rec = (entry or {}).get("record") or {}
    if not isinstance(rec.get("w"), int) or not isinstance(rec.get("l"), int):
        return None
    return {"w": rec["w"], "l": rec["l"], "school_id": str(entry.get("school_id") or "")}


def accept_opponent_record(new, prev):
    """Return (record or None, note). A bad fetch keeps the previous LHSAA count."""
    fresh = stored_record(new) if isinstance(new, dict) and not new.get("error") and new.get("class_district") else None
    previous = prev if isinstance(prev, dict) and isinstance(prev.get("w"), int) and isinstance(prev.get("l"), int) else None
    if fresh:
        if previous:
            old_total = previous["w"] + previous["l"]
            new_total = fresh["w"] + fresh["l"]
            if old_total - new_total >= SHARP_DROP:
                return previous, "record dropped %d to %d; kept previous" % (old_total, new_total)
            if not new.get("games") and old_total > 0:
                return previous, "empty schedule; kept previous"
        return fresh, None
    if previous:
        return previous, "fetch failed; kept previous"
    return None, (new or {}).get("error") or "no schedule"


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


def collect_opponent_records(result, id_maps, previous_records, file_unique, file_ambiguous):
    """Fill W-L for every in-state opponent whose LHSAA name matches exactly."""
    records = {"boys": {}, "girls": {}}
    unmatched = {"boys": [], "girls": []}
    out_of_state = {"boys": [], "girls": []}
    notes = []
    cache = {}
    for gender in ("boys", "girls"):
        for entry in result[gender].values():
            saved = stored_record(entry)
            sid = (saved or {}).get("school_id")
            if sid:
                cache[(gender, sid)] = entry
        for name, entry in result[gender].items():
            saved = stored_record(entry)
            if saved:
                records[gender][name] = saved

    pending = []
    for gender in ("boys", "girls"):
        unique, ambiguous = id_maps.get(gender) or ({}, set())
        if not unique:
            unique = (file_unique or {}).get(gender) or {}
            ambiguous = (file_ambiguous or {}).get(gender) or set()
        for name in opponent_names(result[gender]):
            if name in records[gender]:
                continue
            if opponent_kind(name) == "out_of_state":
                out_of_state[gender].append(name)
                continue
            sid = lookup_opponent_id(name, unique, ambiguous)
            if not sid:
                unmatched[gender].append(name)
                print("unmatched %s %s" % (gender, name), flush=True)
                continue
            pending.append((gender, name, str(sid)))

    if len(pending) > OPPONENT_CAP:
        for gender, name, _sid in pending[OPPONENT_CAP:]:
            unmatched[gender].append(name)
            print("unmatched %s %s (over the %d fetch cap)" % (gender, name, OPPONENT_CAP), flush=True)
        pending = pending[:OPPONENT_CAP]

    print("opponent schedules to fetch: %d (cap %d)" % (len(pending), OPPONENT_CAP), flush=True)
    fetches = 0
    for gender, name, sid in pending:
        key = (gender, sid)
        if key not in cache:
            if fetches:
                time.sleep(OPPONENT_PAUSE)
            cache[key] = pull_team(gender, sid)
            fetches += 1
        previous = (previous_records.get(gender) or {}).get(name)
        chosen, note = accept_opponent_record(cache[key], previous)
        if chosen:
            records[gender][name] = chosen
            if note:
                notes.append("%s %s: %s" % (gender, name, note))
                print("KEEP opp %s %s: %s" % (gender, name, note), flush=True)
            else:
                print("opp  %s %s %d-%d" % (gender, name, chosen["w"], chosen["l"]), flush=True)
        else:
            unmatched[gender].append(name)
            print("unmatched %s %s (%s)" % (gender, name, note), flush=True)

    for gender in ("boys", "girls"):
        unmatched[gender].sort()
        out_of_state[gender].sort()
    print(
        "opponents stored boys %d girls %d; unmatched boys %d girls %d; extra fetches %d"
        % (len(records["boys"]), len(records["girls"]), len(unmatched["boys"]), len(unmatched["girls"]), fetches),
        flush=True,
    )
    return records, unmatched, out_of_state, notes


def main():
    started = time.time()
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
    school_lists = {}
    id_maps = {}

    for gender in ("boys", "girls"):
        try:
            options = load_school_list(gender)
            ids, ambiguous = unique_directory(options)
            school_lists[gender] = options
            id_maps[gender] = (ids, ambiguous)
            dropdown_error = None
            print("%s dropdown: %d schools (%d ambiguous names)" % (gender, len(options), len(ambiguous)), flush=True)
        except Exception as e:  # noqa: BLE001
            ids = None
            id_maps[gender] = ({}, set())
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

    if len(school_lists) == 2:
        write_directory(DIRECTORY_PATH, school_lists)
        print("wrote %s" % DIRECTORY_PATH, flush=True)
    file_unique, file_ambiguous = directory_from_file(DIRECTORY_PATH)
    opponent_records, unmatched, out_of_state, opponent_notes = collect_opponent_records(
        result, id_maps, previous.get("opponent_records") or {}, file_unique, file_ambiguous
    )
    result["opponent_records"] = opponent_records
    result["unmatched_opponents"] = unmatched
    result["out_of_state_opponents"] = out_of_state
    result["problems"] = problems
    # Power ratings are optional: a failure keeps the previous copy and never blocks the LHSAA update.
    try:
        tracked = {g: list(result[g].keys()) for g in ("boys", "girls")}
        power_data, power_notes = power.refresh_power(previous.get("power_ratings"), tracked)
    except Exception as e:  # noqa: BLE001
        power_data, power_notes = previous.get("power_ratings"), ["power ratings step failed: %s" % e]
    if power_data:
        result["power_ratings"] = power_data
    for note in power_notes:
        print("POWER %s" % note, flush=True)
    for g in ("boys", "girls"):
        entry = (power_data or {}).get(g) or {}
        divs = entry.get("divisions") or {}
        found = sum(1 for n in result[g] if power.locate(divs, n)[1])
        print(
            "power %s: %d divisions, %d of %d tracked schools matched%s"
            % (g, len(divs), found, len(result[g]), " (kept previous)" if entry.get("kept") else ""),
            flush=True,
        )
        for n in result[g]:
            if divs and not power.locate(divs, n)[1]:
                print("power %s %s: not listed on Louisiana vs. All Y'all" % (g, n), flush=True)
    atomic_write(raw_path, result)
    status["exit"] = 1 if problems else 0
    status["opponents"] = {
        "matched": {gender: len(opponent_records[gender]) for gender in ("boys", "girls")},
        "unmatched": {gender: unmatched[gender] for gender in ("boys", "girls")},
        "out_of_state": out_of_state,
        "notes": opponent_notes,
    }
    status["power_ratings"] = {
        "notes": power_notes,
        "kept": {g: bool(((power_data or {}).get(g) or {}).get("kept")) for g in ("boys", "girls")},
    }
    status["seconds"] = round(time.time() - started, 1)
    atomic_write(os.path.join(out_dir, "scrape_status.json"), status)
    print("wrote %s (%d teams refreshed, %d kept)" % (raw_path, fresh, len(problems)), flush=True)
    print("runtime %.1f seconds" % status["seconds"], flush=True)
    return status["exit"]


if __name__ == "__main__":
    sys.exit(main())
