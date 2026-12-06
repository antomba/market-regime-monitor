"""Build the market-indicator matrix used in Igor Doroshenko's weekly reviews.

Each signal follows the rule described in the series (episode numbers in
brackets). Where the videos leave a parameter open, the value chosen here is a
named constant marked "NOT STATED".
"""

import json
import os
import sqlite3
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import yfinance as yf

METHOD_VERSION = 2
DATA_DIRS = ["data", "docs/data"]
MISSING = "missing data"

# Enough history for the 200-day credit ratio average and 22-week EMA.
PRICE_PERIOD = "2y"

# [#2, #7, #17, #34] VIX below 15 is bullish, above 15 bearish.
VIX_THRESHOLD = 15.0

# [#4] Junk-bond ETFs: "both moving averages are rising and price trades above
# them" = uptrend; sideways = neutral. NOT STATED: which two averages. 22 and
# 50 are the short and middle averages on his charts (#7: 22, 50 and 200).
ETF_EMA_SPANS = (22, 50)

# [#5, #22] SPX relative to junk bonds, judged by eye on an overlay chart.
# NOT STATED: any number. The SPX/junk-bond ratio is compared with its own
# 200-day mean; within +/-2% counts as "behaving the same" (neutral).
CREDIT_RATIO_MA = 200
CREDIT_RATIO_BAND = 0.02

# [#7] Long-term SPX: direction of the 22-week EMA on the weekly chart.
SPX_WEEKLY_EMA_SPAN = 22

# [#8, #13, #33] New highs vs new lows over 20 days ("за 20-дневный период").
# He reads Barchart's counts for the whole US market with a 500-stock line.
# NOT STATED / data gap: Barchart has no free feed, so the counts are rebuilt
# from S&P 500 members and the 500 line becomes a share of the universe.
NHNL_WINDOW = 20
NHNL_LOWS_PCT = 0.10
SP500_CONSTITUENTS_URL = (
    "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/"
    "main/data/constituents.csv"
)

# [#6, #13, #14] Treasury curve from 3 months to 30 years.
YIELD_SERIES = {
    "3M": "DGS3MO",
    "2Y": "DGS2",
    "5Y": "DGS5",
    "7Y": "DGS7",
    "10Y": "DGS10",
    "20Y": "DGS20",
    "30Y": "DGS30",
}


# ---------- DOWNLOADS ----------
def _field_frame(df, field):
    """Return one price field as a DataFrame with one column per ticker."""
    if df is None or df.empty:
        return None
    if isinstance(df.columns, pd.MultiIndex):
        if field not in df.columns.get_level_values(0):
            return None
        return df[field]
    if field in df.columns:
        return df[[field]]
    return None


def download_fields(tickers, period, fields=("Close",)):
    """Download tickers and return {field: DataFrame[ticker columns]}.

    Tickers that fail in the threaded batch (yfinance's cache can report
    'database is locked') are retried once, one at a time.
    """
    tickers = list(tickers)
    raw = yf.download(
        tickers, period=period, auto_adjust=True, progress=False, threads=True
    )
    out = {}
    for field in fields:
        frame = _field_frame(raw, field)
        if frame is None:
            frame = pd.DataFrame()
        frame = frame.reindex(columns=tickers)
        out[field] = frame

    failed = [t for t in tickers if out[fields[0]][t].dropna().empty]
    for t in failed:
        retry = yf.download(t, period=period, auto_adjust=True, progress=False)
        for field in fields:
            frame = _field_frame(retry, field)
            if frame is not None and not frame.empty:
                out[field] = out[field].combine_first(
                    frame.iloc[:, :1].set_axis([t], axis=1)
                )
    for field in fields:
        out[field] = out[field].reindex(columns=tickers).sort_index()
    return out


def series_or_none(frame, ticker):
    if frame is None or ticker not in frame.columns:
        return None
    s = frame[ticker].dropna()
    return s if not s.empty else None


def fetch_sp500_symbols():
    table = pd.read_csv(SP500_CONSTITUENTS_URL)
    return sorted({s.replace(".", "-") for s in table["Symbol"].dropna()})


def fetch_yields():
    """Latest date on which every maturity has a value: {'3M': 4.1, ...}."""
    key = os.getenv("FRED_API_KEY")
    if not key:
        print("Warning: FRED_API_KEY not set; yield curve will be missing.")
        return None, None
    from fredapi import Fred

    fred = Fred(api_key=key)
    start = (pd.Timestamp.today() - pd.Timedelta(days=60)).strftime("%Y-%m-%d")
    curve = pd.DataFrame(
        {k: fred.get_series(code, observation_start=start) for k, code in YIELD_SERIES.items()}
    ).dropna()
    if curve.empty:
        return None, None
    row = curve.iloc[-1]
    return {k: float(row[k]) for k in YIELD_SERIES}, curve.index[-1]


# ---------- RULES ----------
def vix_level_signal(vix):
    if vix is None:
        return MISSING
    if vix < VIX_THRESHOLD:
        return "bullish"
    if vix > VIX_THRESHOLD:
        return "bearish"
    return "neutral"


def multi_vix_signal(v):
    """[#3] Normal order (short < long) is bullish; short-term volatility
    above long-term is bearish; a bunched or tangled curve is neutral."""
    keys = ["VXST", "VIX", "VXV", "VXMT"]
    if any(v.get(k) is None for k in keys):
        return MISSING
    if v["VXST"] < v["VIX"] < v["VXV"] < v["VXMT"]:
        return "bullish"
    if v["VXST"] > v["VXMT"]:
        return "bearish"
    return "neutral"


def multi_vix_reentry(curve):
    """[#3] Buy point: short-term volatility was above long-term and has just
    dropped back below it (VXST crosses under VXMT)."""
    curve = curve.dropna()
    if len(curve) < 2:
        return False
    prev, today = curve.iloc[-2], curve.iloc[-1]
    return bool(prev["VXST"] > prev["VXMT"] and today["VXST"] < today["VXMT"])


def etf_trend_signal(close):
    """[#4] Both averages rising and price above both = bullish; both falling
    and price below both = bearish; anything else (sideways) = neutral."""
    if close is None or len(close) < 2:
        return MISSING
    emas = [close.ewm(span=s, adjust=False).mean() for s in ETF_EMA_SPANS]
    price = close.iloc[-1]
    rising = all(e.iloc[-1] > e.iloc[-2] for e in emas)
    falling = all(e.iloc[-1] < e.iloc[-2] for e in emas)
    if rising and all(price > e.iloc[-1] for e in emas):
        return "bullish"
    if falling and all(price < e.iloc[-1] for e in emas):
        return "bearish"
    return "neutral"


def junk_bonds_signal(hyg_trend, jnk_trend):
    """[#4] One 'Junk Bonds' row: HYG and JNK must agree."""
    if MISSING in (hyg_trend, jnk_trend):
        return MISSING
    if hyg_trend == jnk_trend:
        return hyg_trend
    return "neutral"


def credit_index(hyg, jnk):
    both = pd.concat([hyg, jnk], axis=1, join="inner").dropna()
    return (both.iloc[:, 0] / both.iloc[0, 0] + both.iloc[:, 1] / both.iloc[0, 1]) / 2


def spx_vs_credit_signal(spx, hyg, jnk):
    """[#5, #22] Is SPX running ahead of junk bonds ('overperforms', bearish:
    SPX tends to fall back to them) or lagging ('underperforms', bullish)?"""
    if spx is None or hyg is None or jnk is None:
        return MISSING
    credit = credit_index(hyg, jnk)
    ratio = (spx / credit).dropna()
    if len(ratio) < CREDIT_RATIO_MA:
        return MISSING
    deviation = ratio.iloc[-1] / ratio.rolling(CREDIT_RATIO_MA).mean().iloc[-1] - 1
    if deviation > CREDIT_RATIO_BAND:
        return "overperforms"
    if deviation < -CREDIT_RATIO_BAND:
        return "underperforms"
    return "neutral"


def spx_long_term_signal(spx, now=None):
    """[#7] Direction of the 22-week EMA on the weekly chart. Only completed
    weeks are used: he reads the weekly bars after Friday's close, and the
    script runs mid-week. `now` is New York wall-clock time (for tests)."""
    if spx is None:
        return MISSING
    if now is None:
        now = pd.Timestamp.now(tz="America/New_York").tz_localize(None)
    weekly = spx.resample("W-FRI").last().dropna()
    week_end_close = weekly.index[-1] + pd.Timedelta(hours=16)
    if now < week_end_close:  # the current week is still open
        weekly = weekly.iloc[:-1]
    if len(weekly) < SPX_WEEKLY_EMA_SPAN + 1:
        return MISSING
    ema = weekly.ewm(span=SPX_WEEKLY_EMA_SPAN, adjust=False).mean()
    if ema.iloc[-1] > ema.iloc[-2]:
        return "bullish"
    if ema.iloc[-1] < ema.iloc[-2]:
        return "bearish"
    return "neutral"


def yield_curve_signal(y):
    """[#6, #13, #14] 3-month above 30-year = inverted; 3-month above any
    other maturity = partly inverted; otherwise normal."""
    if not y or any(y.get(k) is None for k in YIELD_SERIES):
        return MISSING
    short = y["3M"]
    if short > y["30Y"]:
        return "inverted"
    if any(short > y[k] for k in YIELD_SERIES if k != "3M"):
        return "partly inverted"
    return "normal"


def nhnl_counts(high, low, window=NHNL_WINDOW):
    """Per day: stocks at a new `window`-session high / low, and how many
    stocks had enough history to be counted."""
    prior_high = high.shift(1).rolling(window, min_periods=window).max()
    prior_low = low.shift(1).rolling(window, min_periods=window).min()
    valid = prior_high.notna() & high.notna()
    return pd.DataFrame(
        {
            "nh": (high > prior_high).sum(axis=1),
            "nl": (low < prior_low).sum(axis=1),
            "n": valid.sum(axis=1),
        }
    )


def nhnl_signal(nh, nl, n, lows_pct=NHNL_LOWS_PCT):
    """[#8] Bullish: more highs than lows and lows under the line.
    Bearish: more lows than highs and lows over the line. Else neutral."""
    if not n:
        return MISSING
    lows_share = nl / n
    if nh > nl and lows_share < lows_pct:
        return "bullish"
    if nl > nh and lows_share > lows_pct:
        return "bearish"
    return "neutral"


def nhnl_spike_bounce(counts, lows_pct=NHNL_LOWS_PCT):
    """[#13, #33] Buy signal: NH - NL was below the -500 line and has just
    come back above it."""
    counts = counts[counts["n"] > 0]
    if len(counts) < 2:
        return False
    net = (counts["nh"] - counts["nl"]) / counts["n"]
    return bool(net.iloc[-2] < -lows_pct and net.iloc[-1] > -lows_pct)


# ---------- OUTPUT ----------
VALUE_COLUMNS = {
    "VXST": "vxst",
    "VIX": "vix",
    "VXV": "vxv",
    "VXMT": "vxmt",
    "HYG": "hyg",
    "JNK": "jnk",
}


def write_sqlite_snapshot(db_path, payload):
    signal_cols = list(payload["signals"].keys())
    columns = {"date": "TEXT PRIMARY KEY", "method_version": "INTEGER"}
    columns.update({c: "REAL" for c in VALUE_COLUMNS.values()})
    columns.update({c: "TEXT" for c in signal_cols})
    columns.update(
        {
            "values_json": "TEXT",
            "signals_json": "TEXT",
            "events_json": "TEXT",
            "payload_json": "TEXT",
            "created_at": "TEXT",
        }
    )

    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS signals (date TEXT PRIMARY KEY)"
        )
        existing = {row[1] for row in conn.execute("PRAGMA table_info(signals)")}
        for col, col_type in columns.items():
            if col not in existing:
                conn.execute(f"ALTER TABLE signals ADD COLUMN {col} {col_type}")

        row = {
            "date": payload["date"],
            "method_version": payload["method_version"],
            "values_json": json.dumps(payload["values"], separators=(",", ":")),
            "signals_json": json.dumps(payload["signals"], separators=(",", ":")),
            "events_json": json.dumps(payload["events"], separators=(",", ":")),
            "payload_json": json.dumps(payload, separators=(",", ":")),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        row.update({col: payload["values"].get(k) for k, col in VALUE_COLUMNS.items()})
        row.update({c: payload["signals"][c] for c in signal_cols})

        names = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        conn.execute(
            f"INSERT OR REPLACE INTO signals ({names}) VALUES ({marks})",
            list(row.values()),
        )
        conn.commit()
    finally:
        conn.close()


def last(s):
    return None if s is None or s.dropna().empty else float(s.dropna().iloc[-1])


def rounded(v, nd=2):
    return None if v is None or (isinstance(v, float) and np.isnan(v)) else round(v, nd)


# ---------- MAIN ----------
def main():
    # Indices and ETFs.
    idx = download_fields(
        ["^VIX", "^GSPC", "HYG", "JNK"], PRICE_PERIOD
    )["Close"]
    vix_s = series_or_none(idx, "^VIX")
    spx = series_or_none(idx, "^GSPC")
    hyg = series_or_none(idx, "HYG")
    jnk = series_or_none(idx, "JNK")
    if vix_s is None or spx is None:
        raise SystemExit("VIX or S&P 500 not available - cannot proceed")

    # VIX term structure, aligned on common dates. Yahoo has used two ticker
    # names for each of these Cboe indices; try the current one first.
    term_candidates = {
        "VXST": ["^VIX9D", "^VXST"],
        "VXV": ["^VIX3M", "^VXV"],
        "VXMT": ["^VIX6M", "^VXMT"],
    }
    current = [names[0] for names in term_candidates.values()]
    term_raw = download_fields(current, "3mo")["Close"]
    term = {"VIX": vix_s}
    for name, candidates in term_candidates.items():
        s = series_or_none(term_raw, candidates[0])
        if s is None:  # fall back to the legacy ticker only when needed
            s = series_or_none(download_fields(candidates[1:], "3mo")["Close"], candidates[1])
        if s is not None:
            term[name] = s
    have_curve = all(k in term for k in ["VXST", "VIX", "VXV", "VXMT"])
    curve = pd.DataFrame(term).dropna() if have_curve else pd.DataFrame()
    curve_now = curve.iloc[-1].to_dict() if not curve.empty else {"VIX": last(vix_s)}

    # Breadth from S&P 500 members.
    nh = nl = n = None
    nhnl, spike_bounce = MISSING, False
    try:
        symbols = fetch_sp500_symbols()
        px = download_fields(symbols, "3mo", fields=("High", "Low"))
        counts = nhnl_counts(px["High"], px["Low"])
        counts = counts[counts["n"] > 0]
        if not counts.empty:
            nh, nl, n = (int(counts.iloc[-1][c]) for c in ("nh", "nl", "n"))
            nhnl = nhnl_signal(nh, nl, n)
            spike_bounce = nhnl_spike_bounce(counts)
    except Exception as exc:  # network or parsing failure
        print(f"Warning: NH/NL breadth unavailable ({exc}).")

    yields, _ = fetch_yields()

    hyg_trend = etf_trend_signal(hyg)
    jnk_trend = etf_trend_signal(jnk)

    signals = {
        "vix_level": vix_level_signal(last(vix_s)),
        "multi_vix": multi_vix_signal(curve_now) if have_curve else MISSING,
        "junk_bonds": junk_bonds_signal(hyg_trend, jnk_trend),
        "hyg_trend": hyg_trend,
        "jnk_trend": jnk_trend,
        "spx_vs_credit": spx_vs_credit_signal(spx, hyg, jnk),
        "nhnl": nhnl,
        "spx_long_term": spx_long_term_signal(spx),
        "yield_curve": yield_curve_signal(yields),
    }
    events = {
        "multi_vix_reentry": multi_vix_reentry(curve) if have_curve else False,
        "nhnl_spike_bounce": spike_bounce,
    }
    values = {
        "VXST": rounded(curve_now.get("VXST")),
        "VIX": rounded(last(vix_s)),
        "VXV": rounded(curve_now.get("VXV")),
        "VXMT": rounded(curve_now.get("VXMT")),
        "HYG": rounded(last(hyg)),
        "JNK": rounded(last(jnk)),
        "SPX": rounded(last(spx)),
        "NEW_HIGHS": nh,
        "NEW_LOWS": nl,
        "NHNL_UNIVERSE": n,
    }
    if yields:
        values.update({f"Y{k}": rounded(v, 3) for k, v in yields.items()})

    output = {
        "date": spx.index[-1].strftime("%Y-%m-%d"),
        "method_version": METHOD_VERSION,
        "values": values,
        "signals": signals,
        "events": events,
    }

    for data_dir in DATA_DIRS:
        os.makedirs(data_dir, exist_ok=True)
        with open(f"{data_dir}/latest.json", "w") as f:
            json.dump(output, f, indent=2)
        write_sqlite_snapshot(os.path.join(data_dir, "history.sqlite"), output)

    json.dump(output, sys.stdout, indent=2)
    print()


if __name__ == "__main__":
    main()
