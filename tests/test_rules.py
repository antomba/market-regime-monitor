import os
import sqlite3
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import build_signals as bs  # noqa: E402


def daily(values, start="2024-01-01"):
    return pd.Series(values, index=pd.bdate_range(start, periods=len(values)), dtype=float)


def test_vix_level():
    assert bs.vix_level_signal(13.2) == "bullish"
    assert bs.vix_level_signal(18.7) == "bearish"
    assert bs.vix_level_signal(15.0) == "neutral"
    assert bs.vix_level_signal(None) == bs.MISSING


def test_multi_vix_states():
    assert bs.multi_vix_signal({"VXST": 10, "VIX": 12, "VXV": 14, "VXMT": 16}) == "bullish"
    # Short above long without a perfect inversion is still bearish.
    assert bs.multi_vix_signal({"VXST": 25, "VIX": 23, "VXV": 22, "VXMT": 22.5}) == "bearish"
    # Bunched / tangled curve.
    assert bs.multi_vix_signal({"VXST": 22.55, "VIX": 21.67, "VXV": 22.54, "VXMT": 23.48}) == "neutral"
    assert bs.multi_vix_signal({"VXST": None, "VIX": 20, "VXV": 21, "VXMT": 22}) == bs.MISSING


def test_multi_vix_reentry_is_a_cross():
    inverted = {"VXST": 30, "VIX": 28, "VXV": 26, "VXMT": 25}
    normal = {"VXST": 14, "VIX": 15, "VXV": 17, "VXMT": 18}
    assert bs.multi_vix_reentry(pd.DataFrame([normal, inverted, normal]))
    # Only on the day it drops back below, not afterwards.
    assert not bs.multi_vix_reentry(pd.DataFrame([inverted, normal, normal]))
    assert not bs.multi_vix_reentry(pd.DataFrame([normal, inverted]))


def test_etf_trend_three_states():
    assert bs.etf_trend_signal(daily(np.linspace(80, 90, 120))) == "bullish"
    assert bs.etf_trend_signal(daily(np.linspace(90, 80, 120))) == "bearish"
    assert bs.etf_trend_signal(daily([85.0] * 120)) == "neutral"
    # Price slips between the averages: 22-day turns down, 50-day still rises.
    dip = daily(np.r_[np.linspace(80, 90, 119), 88.5])
    assert bs.etf_trend_signal(dip) == "neutral"


def test_junk_bonds_requires_agreement():
    assert bs.junk_bonds_signal("bullish", "bullish") == "bullish"
    assert bs.junk_bonds_signal("bearish", "bearish") == "bearish"
    assert bs.junk_bonds_signal("bullish", "bearish") == "neutral"
    assert bs.junk_bonds_signal("bullish", bs.MISSING) == bs.MISSING


def test_spx_vs_credit_direction():
    n = 300
    flat = daily([100.0] * n)
    rally = daily(np.r_[[100.0] * (n - 20), np.linspace(100, 115, 20)])
    slump = daily(np.r_[[100.0] * (n - 20), np.linspace(100, 85, 20)])
    assert bs.spx_vs_credit_signal(rally, flat, flat) == "overperforms"
    assert bs.spx_vs_credit_signal(slump, flat, flat) == "underperforms"
    assert bs.spx_vs_credit_signal(flat, flat, flat) == "neutral"
    # Ignores a constant HYG/JNK ratio: identical credit and SPX moves.
    both = daily(np.linspace(100, 120, n))
    assert bs.spx_vs_credit_signal(both, both, both) == "neutral"


def test_spx_long_term_weekly_slope():
    after = pd.Timestamp("2030-01-01")
    assert bs.spx_long_term_signal(daily(np.linspace(4000, 5000, 300)), now=after) == "bullish"
    assert bs.spx_long_term_signal(daily(np.linspace(5000, 4000, 300)), now=after) == "bearish"
    assert bs.spx_long_term_signal(daily([4500.0] * 300), now=after) == "neutral"
    assert bs.spx_long_term_signal(daily([4500.0] * 50), now=after) == bs.MISSING


def test_spx_long_term_ignores_open_week():
    # Rising for 60 weeks, then a crash on Monday 2025-03-03 of the open week.
    days = pd.bdate_range("2023-12-29", "2025-03-03")
    values = np.r_[np.linspace(4000, 5000, len(days) - 1), 1000.0]
    spx = pd.Series(values, index=days)
    monday_noon = pd.Timestamp("2025-03-03 12:00")
    assert bs.spx_long_term_signal(spx, now=monday_noon) == "bullish"
    # Once that week has closed, the crash week counts.
    assert bs.spx_long_term_signal(spx, now=pd.Timestamp("2025-03-08")) == "bearish"


def test_yield_curve():
    normal = {"3M": 1.0, "2Y": 1.5, "5Y": 2.0, "7Y": 2.2, "10Y": 2.5, "20Y": 2.9, "30Y": 2.8}
    assert bs.yield_curve_signal(normal) == "normal"  # 20Y > 30Y kink is ignored
    partly = dict(normal, **{"3M": 2.0})
    assert bs.yield_curve_signal(partly) == "partly inverted"
    full = dict(normal, **{"3M": 3.0})
    assert bs.yield_curve_signal(full) == "inverted"
    # 2s10s inverted but 3M below everything: still normal under his rule.
    assert bs.yield_curve_signal(dict(normal, **{"2Y": 2.6})) == "normal"
    assert bs.yield_curve_signal(None) == bs.MISSING


def test_nhnl_counts_and_signal():
    idx = pd.bdate_range("2024-01-01", periods=30)  # window is 20 sessions
    base = pd.DataFrame(100.0, index=idx, columns=list("ABCD"))
    high, low = base.copy(), base.copy() - 1
    high.iloc[-1, 0] = 110  # A new high
    low.iloc[-1, 1] = 80  # B new low
    low.iloc[-1, 2] = 80  # C new low
    counts = bs.nhnl_counts(high, low)
    assert counts.iloc[-1].to_dict() == {"nh": 1, "nl": 2, "n": 4}
    assert counts.iloc[5]["n"] == 0  # not enough history yet

    assert bs.nhnl_signal(nh=300, nl=20, n=500) == "bullish"
    assert bs.nhnl_signal(nh=20, nl=120, n=500) == "bearish"
    assert bs.nhnl_signal(nh=40, nl=30, n=500) == "bullish"
    assert bs.nhnl_signal(nh=60, nl=55, n=500) == "neutral"  # many lows, highs ahead
    assert bs.nhnl_signal(nh=10, nl=20, n=500) == "neutral"  # lows ahead, under the line
    assert bs.nhnl_signal(nh=0, nl=0, n=0) == bs.MISSING


def test_nhnl_spike_bounce_is_a_cross():
    calm = {"nh": 50, "nl": 20, "n": 500}
    washout = {"nh": 5, "nl": 200, "n": 500}
    recovered = {"nh": 30, "nl": 40, "n": 500}
    assert bs.nhnl_spike_bounce(pd.DataFrame([calm, washout, recovered]))
    assert not bs.nhnl_spike_bounce(pd.DataFrame([calm, washout]))
    assert not bs.nhnl_spike_bounce(pd.DataFrame([washout, recovered, recovered]))


def test_sqlite_migrates_old_schema(tmp_path):
    db = tmp_path / "history.sqlite"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE signals (date TEXT PRIMARY KEY, vix REAL, multi_vix TEXT,"
        " values_json TEXT NOT NULL, signals_json TEXT NOT NULL,"
        " payload_json TEXT NOT NULL, created_at TEXT NOT NULL)"
    )
    conn.commit()
    conn.close()

    payload = {
        "date": "2026-12-04",
        "method_version": 2,
        "values": {"VIX": 21.7},
        "signals": {"vix_level": "bearish", "multi_vix": "neutral", "yield_curve": "partly inverted"},
        "events": {"nhnl_spike_bounce": False},
    }
    bs.write_sqlite_snapshot(str(db), payload)
    bs.write_sqlite_snapshot(str(db), payload)  # upsert, not duplicate
    conn = sqlite3.connect(db)
    rows = conn.execute("SELECT date, vix, vix_level, yield_curve, method_version FROM signals").fetchall()
    conn.close()
    assert rows == [("2026-12-04", 21.7, "bearish", "partly inverted", 2)]
