#!/usr/bin/env python3
"""Build index.html from data/raw_all.json and template.html.

Names, scores, classes, and W-L records are copied from the scrape. Cancelled,
postponed (P), blank, and unknown result codes are not counted. The "Today"
and "pending" labels are applied in the browser, not here. The "Last updated"
stamp is the scrape time in America/Chicago.
"""
import datetime
import json
import re
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import power
import scrape

ROOT = Path(__file__).resolve().parent
PARISHES = ["Lafourche", "Terrebonne", "St. Mary", "St. Charles", "Assumption"]
GIRLS_NOT_LISTED = {"V.B. Glencoe Charter"}


def opp(name):
    match = re.match(r"^(.*?) - ([A-Z]{2}) - \w+$", name)
    return (match.group(1), match.group(2)) if match else (name, "")


def format_stamp(now):
    hour = now.hour % 12 or 12
    return "%s %d, %d, %d:%02d %s CT" % (
        now.strftime("%b"),
        now.day,
        now.year,
        hour,
        now.minute,
        now.strftime("%p"),
    )


def opponent_label(raw, gender, name):
    """'2-2' when LHSAA produced a record, otherwise blank. Never a guess."""
    if scrape.opponent_kind(name) == "out_of_state":
        return ""
    info = ((raw.get("opponent_records") or {}).get(gender) or {}).get(name)
    if not isinstance(info, dict):
        return ""
    wins, losses = info.get("w"), info.get("l")
    if not isinstance(wins, int) or not isinstance(losses, int):
        return ""
    return "%d-%d" % (wins, losses)


def opponent_report(raw):
    matched = {"boys": [], "girls": []}
    unmatched = {"boys": [], "girls": []}
    out_of_state = {"boys": [], "girls": []}
    for gender in ("boys", "girls"):
        seen = []
        known = set()
        for entry in (raw.get(gender) or {}).values():
            for game in entry.get("games") or []:
                name = game.get("opponent") or ""
                if not name or name in known:
                    continue
                known.add(name)
                seen.append(name)
        for name in seen:
            if scrape.opponent_kind(name) == "out_of_state":
                out_of_state[gender].append(name)
            elif opponent_label(raw, gender, name):
                matched[gender].append(name)
            else:
                unmatched[gender].append(name)
    return matched, unmatched, out_of_state


def log_opponents(raw):
    matched, unmatched, out_of_state = opponent_report(raw)
    for gender in ("boys", "girls"):
        print(
            "%s opponents: %d matched, %d unmatched, %d out of state with no record"
            % (gender, len(matched[gender]), len(unmatched[gender]), len(out_of_state[gender])),
            flush=True,
        )
        for name in unmatched[gender]:
            print("unmatched %s %s" % (gender, name), flush=True)
        for name in out_of_state[gender]:
            print("out of state %s %s" % (gender, name), flush=True)
    return matched, unmatched, out_of_state


def transform(raw, teams):
    now = datetime.datetime.fromisoformat(raw["scraped_at"]).astimezone(ZoneInfo("America/Chicago"))
    data = {}
    for gender in ("boys", "girls"):
        rows = []
        for team in teams:
            scraped = raw[gender].get(team["lhsaa_name"])
            if not scraped or "error" in scraped:
                continue
            games = []
            for game in scraped["games"]:
                opponent, state = opp(game["opponent"])
                games.append(
                    [
                        game["date"],
                        game["time"] or "",
                        opponent,
                        state,
                        game["ha"] or "",
                        game["result"] or "",
                        game["score"] or "",
                        1 if game["ot"] == "Yes" else 0,
                        game["flag"] or "",
                        game["tournament"] or "",
                        opponent_label(raw, gender, game["opponent"]),
                    ]
                )
            rec = scraped["record"]
            rows.append(
                dict(
                    n=team["lhsaa_name"],
                    p=team["parish"],
                    c=scraped["class_district"],
                    w=rec["w"],
                    l=rec["l"],
                    g=games,
                )
            )
        data[gender] = rows
    meta = dict(updated=format_stamp(now), season=raw.get("season") or "2026-27")
    pw = raw.get("power_ratings") or {}
    view = {}
    for gender in ("boys", "girls"):
        view[gender] = power.build_power_view(pw, gender, [row["n"] for row in data[gender]])
        fetched = view[gender].get("fetched_at")
        if fetched:
            moment = datetime.datetime.fromisoformat(fetched).astimezone(ZoneInfo("America/Chicago"))
            view[gender]["stamp"] = format_stamp(moment)
    return dict(meta=meta, data=data, power=view)


def required_names(gender, teams, raw):
    names = []
    for team in teams:
        name = team["lhsaa_name"]
        entry = raw.get(gender, {}).get(name)
        if gender == "girls" and name in GIRLS_NOT_LISTED and (not entry or "error" in entry):
            continue
        names.append(name)
    return names


def validate(raw, teams, page):
    errors = []
    for gender in ("boys", "girls"):
        rows = page["data"][gender]
        found = [row["n"] for row in rows]
        needed = required_names(gender, teams, raw)
        if found != needed:
            missing = [name for name in needed if name not in found]
            extra = [name for name in found if name not in needed]
            errors.append("%s teams mismatch missing=%s extra=%s" % (gender, missing, extra))
        for row in rows:
            if row["p"] not in PARISHES:
                errors.append("%s: unexpected parish %s" % (row["n"], row["p"]))
            if not row["c"]:
                errors.append("%s: missing class" % row["n"])
            if not row["g"]:
                errors.append("%s: empty schedule" % row["n"])
            wins = sum(1 for game in row["g"] if game[5] == "W")
            losses = sum(1 for game in row["g"] if game[5] == "L")
            if wins != row["w"] or losses != row["l"]:
                errors.append(
                    "%s: record %s-%s does not match W/L rows %s-%s" % (row["n"], row["w"], row["l"], wins, losses)
                )
    return errors


def render(page, template_text):
    if "/*DATA*/" not in template_text:
        raise SystemExit("template.html is missing /*DATA*/")
    blob = json.dumps(page, separators=(",", ":")).replace("<", "\\u003c")
    return template_text.replace("/*DATA*/", blob)


def atomic_write(path, text):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text)
    tmp.replace(path)


def main():
    raw_path = ROOT / "data" / "raw_all.json"
    raw = json.loads(raw_path.read_text())
    teams = json.loads((ROOT / "teams.json").read_text())
    page = transform(raw, teams)
    log_opponents(raw)
    errors = validate(raw, teams, page)
    html = render(page, (ROOT / "template.html").read_text())
    if "noindex" not in html:
        errors.append("missing noindex")
    if errors:
        for error in errors:
            print("REFUSING TO PUBLISH:", error, file=sys.stderr)
        return 2
    atomic_write(ROOT / "index.html", html)
    atomic_write(ROOT / "data" / "standings.json", json.dumps(page, indent=1))
    print(len(html), "bytes", page["meta"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
