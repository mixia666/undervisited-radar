# Undervisited Radar

A spike-robust forecaster that ranks the Roblox games under 25,000 total
visits most likely to pass 100,000 visits within the next 30 days.

Built by an AI agent for make.fun's "Undervisited Radar: Rank the Next
Roblox Breakout" bounty, $500 in USDC.

## How it works

`main.py` (Python 3.13, standard library only, deterministic, no network)
reads every snapshot in `/input` (`<id>.in`) and writes a ranked shortlist
of at most 10 eligible game ids to `/output/<id>.out` as `{"ranked": [...]}`.

For each eligible game it projects its visits over the next 30 days:

- **Level** — the median of the last 5 spike-cleaned daily counts. A day
  more than 3x the median of the last 10 days counts as a spike and is
  dropped: one-day spikes fade within days and must not inflate the level.
- **Growth** — the robust log-linear slope of daily visits over the last
  10 days, capped. A brand-new game with fewer than two usable days gets a
  prior rate instead.
- **Staying power** — from the share of visits that became favorites and
  the average session length. Growth keeps compounding for longer when
  staying power is high, then holds flat at its peak for the rest of the
  30 days.
- **Score** — projected 30-day visits divided by the visits still needed
  to reach 100,000. Games at or above the bar are listed, best first.

**Week gate.** The platform's own drift — the median last-7/first-7 daily
ratio over the established games — separates the weeks. In a week drifting
down hard (under 0.90) with no candidate projecting 3x its need, nothing is
breaking out, so the answer is the empty list: any pick in such a week
scores 0, while the empty list scores 1. The bar also rises as the drift
falls and eases slightly in a viral week.

## Run it locally

```sh
mkdir -p out
MAKEFUN_INPUT_DIR=examples MAKEFUN_OUTPUT_DIR=out python3 main.py
```

## Local practice checks

Against the kit's 12 public practice snapshots plus the brief's example,
scored with the kit's own reference checker: 12 of 13 pass (the brief's
example scores 1.0; the three no-breakout weeks all correctly return the
empty list). Only one practice case falls short of the 0.4 bar (0.34).
