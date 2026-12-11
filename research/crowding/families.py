"""The frozen rule library. Every variant votes +1 (up), -1 (down), 0 (neutral) or NaN (missing / not ready)
at each decision time, using only bars that were complete and visible by then.

Decision rows: one per 1-minute bar inside the session. decision_ts = the time that bar (and every earlier bar) was
visible = running max of obs_ts (>= bar start + 60s). A k-minute bar is visible at max(bucket end, its 1m bars' obs_ts).

Variants (rules-v1). Names ending in `_new` are new rules written for this lab, not ports of an existing bot:
  orb15_state / orb30_state  opening range = high/low of the first 15 / 30 one-minute bars. After it is complete:
                             1m close > range high -> +1, < range low -> -1, else 0. (Entry condition of
                             research/signals.py `orb15`, re-expressed as a per-bar state.)
  ema9_vwap_3m_new           3-minute bars anchored 9:30 ET. EMA9 of 3m closes (continuous across sessions, needs 9
                             bars). Session VWAP = cum(OHLC4 * volume) / cum(volume) over 1m bars (IEX volume).
                             close > EMA9 > VWAP -> +1; close < EMA9 < VWAP -> -1; else 0. NOTE: the repo has no 3-minute
                             EMA9/OHLC4-VWAP rule; this is a new definition, not the old one.
  repo_supertrend_5m / _15m  the repo's own Supertrend (signals.py: ATR 10, hl2, x3) on 5m / 15m bars via an adapter;
                             vote = trend direction once ATR is warm.
  vwap_z2_fade_1m            after 30 bars: dev = close - VWAP; sd = std(dev) of the session's earlier bars;
                             |dev| > 2 sd -> vote against dev, else 0. (Like research/signals.py `vwap_fade`, from 10:00.)
  rsi14_5m_revert            the repo's RSI (signals.py, Wilder 14) on 5m closes: > 70 -> -1, < 30 -> +1, else 0.
"""
import importlib.util
import os

import numpy as np
import pandas as pd

from . import config as C

ALL_VARIANTS = ("orb15_state", "orb30_state", "ema9_vwap_3m_new", "repo_supertrend_5m", "repo_supertrend_15m",
                "vwap_z2_fade_1m", "rsi14_5m_revert")
_repo = None


def repo_signals():
    """Load the repo-root signals.py by path (a module named `signals` also exists under research/)."""
    global _repo
    if _repo is None:
        spec = importlib.util.spec_from_file_location("spy0dte_repo_signals", os.path.join(C.ROOT, "signals.py"))
        _repo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_repo)
    return _repo


def decision_rows(bars, opens):
    """One row per 1m bar with decision_ts (monotone visible time), minute index k from the real open, VWAP."""
    df = bars.sort_values("ts").reset_index(drop=True).copy()
    df["decision_ts"] = df.groupby("session")["obs_ts"].cummax()
    df["k"] = ((df["ts"] - df["session"].map(opens)) / pd.Timedelta(minutes=1)).astype(int)
    tp = (df["open"] + df["high"] + df["low"] + df["close"]) / 4
    pv = (tp * df["volume"]).groupby(df["session"]).cumsum()
    vv = df["volume"].groupby(df["session"]).cumsum()
    df["vwap"] = np.where(vv > 0, pv / vv.where(vv > 0, 1), np.nan)
    df["sess_open"] = df.groupby("session")["open"].transform("first")
    return df


def resample_k(df, k, opens):
    """k-minute bars per session anchored at the session open; visible at max(bucket end, member obs_ts)."""
    o = df["session"].map(opens)
    b = ((df["ts"] - o) / pd.Timedelta(minutes=k)).astype(int)
    g = df.assign(bucket=b).groupby(["session", "bucket"], sort=True)
    out = pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(),
                        "close": g["close"].last(), "volume": g["volume"].sum(), "obs_max": g["obs_ts"].max(),
                        "vwap_end": g["vwap"].last()}).reset_index()
    start = out["session"].map(opens) + out["bucket"] * pd.Timedelta(minutes=k)
    out["ts"] = start
    end = start + pd.Timedelta(minutes=k)
    out["avail"] = out["obs_max"].where(out["obs_max"] > end, end)
    out = out.sort_values("ts").reset_index(drop=True)
    out["avail"] = out["avail"].cummax()
    return out


def asof(rows, kbars, col):
    """Value of kbars[col] from the latest k-bar visible at each row's decision_ts (NaN before the first)."""
    left = rows[["decision_ts"]].reset_index().sort_values("decision_ts")
    right = kbars[["avail", col]].rename(columns={"avail": "decision_ts"}).sort_values("decision_ts")
    m = pd.merge_asof(left, right, on="decision_ts", direction="backward")
    return m.set_index("index")[col].reindex(rows.index).to_numpy(float)


def asof_same_session(rows, kbars, col):
    """As `asof`, but only from a k-bar of the same session (for rules that reset each day)."""
    left = rows[["decision_ts", "session"]].reset_index().sort_values("decision_ts")
    right = kbars[["avail", "session", col]].rename(columns={"avail": "decision_ts"}).sort_values("decision_ts")
    m = pd.merge_asof(left, right, on="decision_ts", by="session", direction="backward")
    return m.set_index("index")[col].reindex(rows.index).to_numpy(float)


def v_orb(rows, n):
    out = np.full(len(rows), np.nan)
    for _, idx in rows.groupby("session").groups.items():
        g = rows.loc[idx]
        rng = g[g["k"] < n]
        if len(rng) < n - 2:                       # opening range has gaps -> missing all day
            continue
        hi, lo = rng["high"].max(), rng["low"].min()
        ready = g["k"] >= n - 1                    # the range's last bar has closed
        c = g["close"].to_numpy()
        v = np.where(c > hi, 1.0, np.where(c < lo, -1.0, 0.0))
        out[rows.index.get_indexer(idx)] = np.where(ready.to_numpy(), v, np.nan)
    return out


def v_ema9_vwap_3m(rows, opens):
    k3 = resample_k(rows, 3, opens)
    k3["ema9"] = k3["close"].ewm(span=9, adjust=False).mean()
    k3.loc[k3.index < 8, "ema9"] = np.nan
    c, e, w = k3["close"], k3["ema9"], k3["vwap_end"]
    k3["vote"] = np.where(e.isna() | w.isna(), np.nan,
                          np.where((c > e) & (e > w), 1.0, np.where((c < e) & (e < w), -1.0, 0.0)))
    return asof_same_session(rows, k3, "vote")


def v_supertrend(rows, opens, k):
    kb = resample_k(rows, k, opens)
    S = repo_signals()
    n = S.ST["period"]
    if len(kb) < n + 1:
        return np.full(len(rows), np.nan)
    df = kb[["high", "low", "close"]].copy()
    S.supertrend(df)                                # repo code, unchanged; adds st_up / st_dn / st_trend
    kb["vote"] = np.where(df["st_up"].isna(), np.nan, df["st_trend"].astype(float))
    return asof(rows, kb, "vote")


def v_vwap_z(rows, min_bars=30, z=2.0):
    out = np.full(len(rows), np.nan)
    for _, idx in rows.groupby("session").groups.items():
        g = rows.loc[idx]
        dev = (g["close"] - g["vwap"]).to_numpy()
        prior_sd = pd.Series(dev).expanding().std(ddof=0).shift(1).to_numpy()     # earlier bars only
        k = g["k"].to_numpy()
        v = np.where(np.abs(dev) > z * prior_sd, -np.sign(dev), 0.0)
        v = np.where((k >= min_bars) & (prior_sd > 0), v, np.nan)
        out[rows.index.get_indexer(idx)] = v
    return out


def v_rsi_revert(rows, opens):
    kb = resample_k(rows, 5, opens)
    r = repo_signals().rsi(kb["close"].to_numpy(), 14)
    kb["vote"] = np.where(np.isnan(r), np.nan, np.where(r > 70, -1.0, np.where(r < 30, 1.0, 0.0)))
    return asof(rows, kb, "vote")


def compute_votes(bars, cal, variants=ALL_VARIANTS):
    """DataFrame: session, ts, decision_ts, k, close, vwap, sess_open + one column per variant vote."""
    opens = {d: cal.open_close(d)[0] for d in bars["session"].unique()}
    rows = decision_rows(bars, opens)
    fns = {"orb15_state": lambda: v_orb(rows, 15), "orb30_state": lambda: v_orb(rows, 30),
           "ema9_vwap_3m_new": lambda: v_ema9_vwap_3m(rows, opens),
           "repo_supertrend_5m": lambda: v_supertrend(rows, opens, 5),
           "repo_supertrend_15m": lambda: v_supertrend(rows, opens, 15),
           "vwap_z2_fade_1m": lambda: v_vwap_z(rows), "rsi14_5m_revert": lambda: v_rsi_revert(rows, opens)}
    for v in variants:
        if v not in fns:
            raise ValueError(f"unknown variant {v!r}; known: {sorted(fns)}")
        rows[f"v_{v}"] = fns[v]()
    return rows
