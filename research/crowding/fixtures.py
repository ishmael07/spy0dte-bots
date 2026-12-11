"""SYNTHETIC FIXTURE generator — invented prices for tests and the watermarked demo report. Never market data.

Deterministic for a given seed: SPY 1-minute bars (random walk with trend / chop days) and 0DTE quotes for strikes
around the open from a Black-Scholes price with a fixed volatility, with deliberate defects injected (dropped,
crossed, locked and stale quotes, a quote outage, zero sizes) so the cleaning and skip logic is exercised.
"""
import math
from datetime import date, timedelta

import numpy as np
import pandas as pd

from .calendar import Calendar

DEFAULT = dict(seed=7, start="2025-06-02", sessions=40, spot=600.0, vol=0.15, strikes=8)
_erf = np.frompyfunc(math.erf, 1, 1)


def ncdf(x):
    return 0.5 * (1 + _erf(np.asarray(x, float) / math.sqrt(2)).astype(float))


def bs(S, K, T, vol, right):
    T = np.maximum(T, 1e-9)
    d1 = (np.log(S / K) + 0.5 * vol * vol * T) / (vol * np.sqrt(T))
    d2 = d1 - vol * np.sqrt(T)
    call = S * ncdf(d1) - K * ncdf(d2)
    return call if right == "C" else call - S + K


def sessions(cal, start, n):
    out, d = [], date.fromisoformat(start)
    while len(out) < n:
        s = d.isoformat()
        if cal.is_session(s):
            out.append(s)
        d += timedelta(days=1)
    return out


def generate(params=None):
    p = dict(DEFAULT, **(params or {}))
    rng = np.random.default_rng(p["seed"])
    cal = Calendar()
    spot = p["spot"]
    bars, quotes = [], []
    days = sessions(cal, p["start"], p["sessions"])
    outage_day = days[len(days) // 2]
    for d in days:
        o, c = cal.open_close(d)
        n = int((c - o) / pd.Timedelta(minutes=1))
        drift = rng.choice([-1, 0, 0, 1]) * 0.00006 * spot          # trend days vs chop days
        steps = rng.normal(drift, 0.00045 * spot, n)
        path = spot * (1 + rng.normal(0, 0.002)) + np.cumsum(steps)
        op = np.concatenate([[path[0] - steps[0]], path[:-1]])
        hi = np.maximum(op, path) + np.abs(rng.normal(0, 0.02 * spot / 600, n))
        lo = np.minimum(op, path) - np.abs(rng.normal(0, 0.02 * spot / 600, n))
        ts = o + pd.to_timedelta(np.arange(n), unit="m")
        b = pd.DataFrame(dict(session=d, ts=ts, open=op, high=hi, low=lo, close=path,
                              volume=rng.integers(2000, 20000, n).astype(float)))
        b["obs_ts"] = b["ts"] + pd.Timedelta(seconds=60)
        bars.append(b)
        k0 = round(path[0])
        strikes = np.arange(k0 - p["strikes"], k0 + p["strikes"] + 1, dtype=float)
        T = ((c - ts) / pd.Timedelta(days=365)).to_numpy(float)
        obs = ts + pd.Timedelta(seconds=61) + pd.to_timedelta(rng.integers(0, 20, n), unit="s")
        for right in ("C", "P"):
            for k in strikes:
                mid = np.maximum(bs(path, k, T, p["vol"], right), 0.005)
                half = np.maximum(0.005, np.round(0.015 * mid, 2))
                bid, ask = np.round(np.maximum(mid - half, 0), 2), np.round(mid + half, 2)
                ask = np.maximum(ask, bid + 0.01)
                q = pd.DataFrame(dict(session=d, expiry=d, strike=k, right=right, multiplier=100, bid=bid, ask=ask,
                                      bid_size=rng.integers(0, 60, n).astype(float), ask_size=rng.integers(0, 60, n).astype(float),
                                      obs_ts=obs, quote_ts=obs - pd.Timedelta(seconds=1)))
                keep = rng.random(n) > 0.02                          # 2% dropped
                r = rng.random(n)
                q.loc[r < 0.003, "bid"] = q["ask"] + 0.05               # crossed
                q.loc[(r >= 0.003) & (r < 0.006), "bid"] = q["ask"]     # locked
                q.loc[(r >= 0.006) & (r < 0.009), "quote_ts"] = q["obs_ts"] - pd.Timedelta(seconds=300)   # stale
                if d == outage_day:                                     # 25-minute quote outage at 11:00 ET
                    out0 = o + pd.Timedelta(minutes=90)
                    keep &= ~((q["obs_ts"] >= out0) & (q["obs_ts"] < out0 + pd.Timedelta(minutes=25))).to_numpy()
                quotes.append(q[keep])
        spot = path[-1]
    bars = pd.concat(bars, ignore_index=True)
    quotes = pd.concat(quotes, ignore_index=True)
    quotes["underlying"] = "SPY"
    quotes["vendor"], quotes["feed"] = "synthetic", "synthetic"
    quotes["ts_convention"] = "synthetic: obs_ts = bar end + 1..20s; quote_ts = obs_ts - 1s"
    bars["vendor"], bars["feed"] = "synthetic", "synthetic"
    from .data import option_id
    quotes["option_id"] = [option_id(e, r, k) for e, r, k in zip(quotes["expiry"], quotes["right"], quotes["strike"])]
    return bars, quotes
