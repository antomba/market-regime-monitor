# Market Regime Monitor

The market-indicator matrix from Igor Doroshenko's weekly US stock market
reviews (Admiral Markets video series), rebuilt from public data and
published to GitHub Pages every weekday.

Live dashboard: https://antomba.github.io/market-regime-monitor/

## Signals

Each row follows the rule stated in the videos. Episode numbers are in
brackets. Every signal can also read `missing data` if its source fails.

| Signal | Key | Rule |
|---|---|---|
| VIX | `vix_level` | Below 15 bullish, above 15 bearish [#2, #7, #17, #34] |
| Multi-VIX | `multi_vix` | 9-day < 30-day < 3-month < 6-month VIX (normal order) is bullish. Short-term above long-term (VXST > VXMT) is bearish. Bunched or out of order is neutral [#3] |
| Junk Bonds | `junk_bonds` | Both moving averages rising and price above them is bullish. Both falling and price below is bearish. Sideways is neutral. HYG and JNK each get this rule (`hyg_trend`, `jnk_trend`). The row is bullish or bearish only when they agree [#4] |
| SPX vs Junk Bonds | `spx_vs_credit` | SPX lagging junk bonds (`underperforms`) is **bullish**, because SPX tends to catch up. SPX running ahead (`overperforms`) is **bearish**. Moving together is neutral [#5, #22] |
| New Highs / New Lows | `nhnl` | More 20-day highs than lows, with lows under the 500 line, is bullish. More lows than highs, with lows over the line, is bearish. Otherwise neutral [#8, #13, #33] |
| SPX Long Term | `spx_long_term` | Direction of the 22-week EMA on completed weekly bars [#7] |
| Treasury Yield Curve | `yield_curve` | 3-month yield above the 30-year is `inverted`. Above any of 2/5/7/10/20-year is `partly inverted`. Otherwise `normal` [#6, #13, #14] |

Buy signals (the `events` block, shown on the dashboard only when they fire):

- `multi_vix_reentry`: short-term volatility was above long-term and drops
  back below it (VXST crosses under VXMT) [#3].
- `nhnl_spike_bounce`: new highs minus new lows was below −500 and comes back
  above it [#13, #33].

### Where the code has to go beyond the videos

The videos leave these open. Each one is a constant marked `NOT STATED` in
`scripts/build_signals.py`:

1. **Junk Bonds averages.** He says "both moving averages" but not which
   ones. The code uses the 22- and 50-day EMAs, matching the averages on his
   charts.
2. **SPX vs Junk Bonds.** He judges it by eye on an overlay chart. The code
   compares the SPX / junk-bond ratio with its 200-day mean. Within ±2%
   counts as moving together. The junk-bond index is the average of HYG and
   JNK, each rebased to 1.
3. **New highs / new lows data.** He reads Barchart's counts for the whole
   US market. Barchart has no free feed, so the code counts S&P 500 stocks
   and turns his 500-stock line into 10% of them. This line is not
   calibrated against Barchart.
4. **HYG and JNK disagreeing.** He only shows them moving together. The code
   shows `neutral`.

### Differences from the videos

- **Timing.** He fills the matrix on Sunday from Friday's closes. The
  workflow runs every weekday at 15:00 UTC, during the US session, so VIX,
  breadth and the other daily values are intraday. SPX Long Term uses only
  finished weeks. The buy signals can fire on any day.
- **Industry Group.** He uses it as a long-term row in the matrix, but none
  of the transcripts define it, so it is not included.

## Data sources

- Yahoo Finance via `yfinance`: VIX, VIX9D, VIX3M, VIX6M, S&P 500, HYG, JNK,
  and daily highs and lows of S&P 500 members
- S&P 500 member list: [datasets/s-and-p-500-companies](https://github.com/datasets/s-and-p-500-companies)
- FRED: Treasury yields `DGS3MO`, `DGS2`, `DGS5`, `DGS7`, `DGS10`, `DGS20`, `DGS30`
  (needs `FRED_API_KEY`; without it the yield curve shows `missing data`)

## Outputs

- `data/latest.json` and `docs/data/latest.json`: the latest run, with
  `date` (last trading day), `method_version`, `values`, `signals` and
  `events`.
- `data/history.sqlite` and `docs/data/history.sqlite`: one row per trading
  day in table `signals`, upserted by date. New columns are added to an
  existing table automatically. Rows from before the current method have an
  empty `method_version` and were calculated with the older rules.

## Repo layout

- `scripts/build_signals.py`: downloads data, applies the rules, writes outputs
- `docs/`: GitHub Pages dashboard (`index.html`, `app.js`) and its data copy
- `data/`: output copy for other consumers
- `tests/test_rules.py`: unit tests for every rule and the database upgrade
- `.github/workflows/daily.yml`: weekday build and commit

## Running locally

```bash
python3 -m venv .venv
```

```bash
.venv/bin/pip install -r requirements.txt pytest
```

```bash
.venv/bin/python -m pytest -q tests
```

```bash
FRED_API_KEY=your_key .venv/bin/python scripts/build_signals.py
```

The build writes to `data/` and `docs/data/` in the current directory.
Run it from a scratch copy if you don't want to change the committed files.

## Automation

`.github/workflows/daily.yml` runs at 15:00 UTC on weekdays (and on manual
dispatch). It rebuilds the signals and commits `latest.json` and
`history.sqlite` in both data folders. `FRED_API_KEY` comes from the
repository secrets.
