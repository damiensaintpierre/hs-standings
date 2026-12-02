# Area high school basketball

Unofficial schedules, results, and records for LHSAA boys and girls basketball in Lafourche, Terrebonne, St. Mary, and St. Charles parishes. Every name, score, and record comes from [LHSAA](https://www.lhsaaonline.org/). Nothing here is an official record.

The site is a single page, `index.html`, meant for GitHub Pages. It is marked `noindex` and `robots.txt` disallows all crawlers.

## Update the page

```bash
python3 scrape.py && python3 build_html.py
```

`scrape.py` POSTs each school's schedule (`yr=1` is the 2026-27 season) and writes `data/raw_all.json`. `build_html.py` writes `index.html` and `data/standings.json`. The "Last updated" line is that run's time in America/Chicago. "Today" and "pending" are filled in by the visitor's browser from the current Central date.

Records count games LHSAA lists as W or L, including tournament games. Cancelled and postponed (LHSAA code P) are not counted. Any other result code is shown as LHSAA sent it and is not counted. A past date with no result is labeled pending.

An expanded schedule shows the opponent's overall W-L for the same gender when that opponent's name matches one LHSAA school exactly (`at Thibodaux (2-2)`). Schools outside the four parishes are included. Out-of-state and unmatched names are left blank, and those names are printed when the page is built. `lhsaa_directory.json` is the school list from the latest scrape.

If a school's fetch fails, the schedule comes back empty, or the counted record or the number of games drops by 3 or more, that school keeps its previous data. A run that had to do that still publishes the complete page, then exits with an error so the failure is visible. If a school would be missing entirely, or if LHSAA could not be refreshed at all, nothing is written and the live page stays as it was.

V.B. Glencoe Charter is on the boys list only. LHSAA does not list a girls team.

## GitHub Actions

`.github/workflows/refresh.yml` runs on a schedule Monday through Saturday at 12:00 UTC, which is 6:00 AM Central while the season is on standard time (through the second Sunday in March) and 7:00 AM Central after daylight time begins. GitHub sometimes starts the job a few minutes late. It can also be run by hand with "Run workflow".

The job scrapes, rebuilds, and commits only when `index.html` or the data files changed. A partial or empty page is not committed. The job fails if any school had to keep its previous data.

Next season, change `SEASON_YEAR` and `SEASON_LABEL` together at the top of `scrape.py` (`yr=1` is 2026-27).

## Publish on GitHub Pages

The page is served from the repository root. In the repo settings:

1. **Settings → Pages → Build and deployment → Source:** Deploy from a branch. **Branch:** `main`, folder **`/ (root)`**.
2. **Settings → Actions → General → Workflow permissions:** Read and write. The workflow asks for `contents: write`, and this setting has to allow it or the daily commit cannot be pushed.
3. If `main` has branch protection that blocks direct pushes, let GitHub Actions push, or the scheduled update cannot land.

The Pages URL is https://damiensaintpierre.github.io/hs-standings/

Colors are navy (`#13294B`), Carolina blue (`#4B9CD3`), and silver (`#C0C5CC`, page `#EEF1F4`). Win totals and the tournament label use a darker Carolina blue (`#316B9C`) so that small text meets WCAG AA on the silver page. Text on Carolina blue fills is navy. White text is used only on navy.
