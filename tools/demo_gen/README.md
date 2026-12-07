# Demo sample-week generator (RRW-CWC-034)

Builds each closed week for the 5 sample people on runtimerepublic.com/demo.

| Folder | What it holds |
|---|---|
| `demo/data/people/<key>.yaml` | Each person's pay schedule, benefits, weekly habits (amount ranges) and monthly bills, as of week 2026-49 |
| `demo/data/cards/calendar/` | Life cards that hit everyone on real dates (property tax, Christmas, COLA, Part B) — each with an official source or UNVERIFIED |
| `demo/data/cards/personal/<key>/<week>.yaml` | One personal life card per person per week; its `effects` change the data before its text is written |
| `demo/weeks/<week>/<key>.json` | The built week (2026-48 and 2026-49 are the hand-made originals) |
| `demo/index.html`, `demo/week-<week>.html` | Pages; index.html is always the newest week. The week picker links them |

Commands (from the repo root, Python 3 + PyYAML):

```
python tools/demo_gen/build_week.py --week 2026-50          # only after Sat Dec 12 (a week is built after it closes)
python tools/demo_gen/build_week.py --week auto             # what the Saturday GitHub Action runs
python tools/demo_gen/build_week.py --pages-only            # rebuild pages after editing demo/index.html
```

Effect types: `pay_pct`, `extra_pay` (lands on the next paycheck), `withholding`, `benefit_pct`, `part_b`, `one_time`,
`recurring_add`, `recurring_remove`, `bill_change`, `habit_scale`, `savings_transfer`, `note`.
Same week in, same numbers out (seeded from the week and the person). The build stops on any failed smoke test or bad card.
Edit the engine in `demo/index.html`, then run `--pages-only` so every week page gets the change.
Links: `#jordan&week=2026-49&tab=ssprop&at=ss-debate`; links without `week=` open the newest week.

## Written tabs (RRW-CWC-035)
`tools/demo_gen/tabs.py` keeps each tab's wording and moves only its numbers: the numbers last week shows are
recomputed with the same formulas and swapped for this week's. Paycheck and Built-in tax use the last pay stub;
Social Security counts this calendar year's payments; Coffee is rebuilt from the week's coffee lines; Ledger and
Missed receipts follow the week. If one old number would need two new values, the build stops instead of guessing.
The Officials tab is real-world data (officeholders) and is not generated: check it by hand after January 2027.
