"""Load + normalize the underlying bars and option quotes. Everything is UTC inside the lab.

Normalized underlying bars (one row per 1-minute bar):
  session (YYYY-MM-DD ET date), ts (bar start, UTC), open, high, low, close, volume,
  obs_ts (UTC time the completed bar could be seen; >= ts + 60s), vendor, feed
Normalized option quotes (one row per observed quote):
  session, option_id, underlying, expiry (YYYY-MM-DD), strike, right ('C'/'P'), multiplier, bid, ask,
  bid_size, ask_size (NaN = not provided), quote_ts (vendor quote time, NaT = not provided),
  obs_ts (UTC time we could see it), vendor, feed, ts_convention, quality ('ok' or the exclusion reason)
"""
import glob
import hashlib
import json
import os

import numpy as np
import pandas as pd

from . import config as C
from .calendar import Calendar

BAR_COLS = ["session", "ts", "open", "high", "low", "close", "volume", "obs_ts", "vendor", "feed"]
QUOTE_COLS = ["session", "option_id", "underlying", "expiry", "strike", "right", "multiplier", "bid", "ask",
              "bid_size", "ask_size", "quote_ts", "obs_ts", "vendor", "feed", "ts_convention", "quality"]
STALE_AFTER_S = 120   # only checked when the vendor gives a quote timestamp


class Dataset:
    def __init__(self, bars, quotes, tier, notes, inputs, raw_counts, size_available, cal):
        self.bars, self.quotes, self.tier, self.notes = bars, quotes, tier, notes
        self.inputs, self.raw_counts, self.size_available, self.cal = inputs, raw_counts, size_available, cal


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def option_id(session, right, strike):
    return f"SPY{session[2:4]}{session[5:7]}{session[8:10]}{right}{int(round(strike * 1000)):08d}"


# --------------------------------------------------------------------------------------------- repo live JSON
def load_repo_live(cfg, cal):
    d = cfg["data"]
    live = C.resolve(d["live_dir"])
    lag = pd.Timedelta(seconds=d.get("quote_obs_lag_seconds", 120))
    qfiles = sorted(glob.glob(os.path.join(live, "quotes_*.json")))
    bfiles = sorted(glob.glob(os.path.join(live, "spy_1m_*.json")))
    inputs, notes, bars, quotes = [], [], [], []
    raw = dict(bar_rows=0, quote_rows=0)
    for f in bfiles:
        day = os.path.basename(f)[7:17]
        inputs.append(dict(path=os.path.relpath(f, C.ROOT), sha256=sha256_file(f)))
        rows = json.load(open(f))
        raw["bar_rows"] += len(rows)
        if not rows:
            notes.append(f"{day}: underlying file has 0 bars")
            continue
        b = pd.DataFrame({"ts": pd.to_datetime([r["begins_at"] for r in rows], utc=True),
                          "open": [float(r["open_price"]) for r in rows], "high": [float(r["high_price"]) for r in rows],
                          "low": [float(r["low_price"]) for r in rows], "close": [float(r["close_price"]) for r in rows],
                          "volume": [float(r["volume"]) for r in rows]})
        b["session"] = day
        bars.append(b)
    for f in qfiles:
        day = os.path.basename(f)[7:17]
        inputs.append(dict(path=os.path.relpath(f, C.ROOT), sha256=sha256_file(f)))
        log = json.load(open(f))
        recs = []
        for key, minutes in log.items():
            right, strike = key[0], float(key[1:])
            for hm, (bid, ask) in minutes.items():
                recs.append((right, strike, hm, bid, ask))
        raw["quote_rows"] += len(recs)
        if not recs:
            continue
        q = pd.DataFrame(recs, columns=["right", "strike", "hm", "bid", "ask"])
        key_ts = pd.to_datetime(day + "T" + q["hm"] + ":00Z", utc=True)
        q["obs_ts"] = key_ts + lag
        q["session"] = day
        q["expiry"] = day                       # alpaca/feed.py only records expiration_date=today
        quotes.append(q.drop(columns="hm"))
    bars = pd.concat(bars, ignore_index=True) if bars else pd.DataFrame(columns=["ts"])
    bars["obs_ts"] = bars["ts"] + pd.Timedelta(minutes=1)
    bars["vendor"], bars["feed"] = d.get("vendor", "alpaca"), d.get("underlying_feed", "iex")
    quotes = pd.concat(quotes, ignore_index=True) if quotes else pd.DataFrame(columns=["right", "strike", "obs_ts", "session", "expiry", "bid", "ask"])
    quotes["underlying"] = "SPY"
    quotes["multiplier"] = d.get("multiplier", 100)
    quotes["bid_size"] = np.nan
    quotes["ask_size"] = np.nan
    quotes["quote_ts"] = pd.Series(pd.NaT, index=quotes.index, dtype="datetime64[ns, UTC]")
    quotes["vendor"], quotes["feed"] = d.get("vendor", "alpaca"), d.get("option_feed", "indicative")
    quotes["ts_convention"] = f"poll-minute key (UTC HH:MM, minute before the poll); obs_ts = key + {lag.seconds}s"
    quotes["option_id"] = [option_id(s, r, k) for s, r, k in zip(quotes["session"], quotes["right"], quotes["strike"])]
    tier = "quote snapshot approximation"
    if d.get("option_feed") == "opra":
        notes.append("option_feed=opra declared, but poll snapshots carry no quote timestamp -> still a snapshot approximation")
    notes.append("Alpaca 'indicative' option feed: derived quotes, not consolidated NBBO; no bid/ask sizes stored")
    notes.append("bid == ask rows are back-filled option trade closes (alpaca/feed.py backfill_quotes) and are excluded")
    return finish(bars, quotes, tier, notes, inputs, raw, cfg, cal)


# --------------------------------------------------------------------------------------------- generic files
def read_table(path):
    path = C.resolve(path)
    return pd.read_parquet(path) if path.endswith(".parquet") else pd.read_csv(path)


def load_files(cfg, cal):
    d = cfg["data"]
    bars, quotes = read_table(d["bars_path"]), read_table(d["quotes_path"])
    inputs = [dict(path=p, sha256=sha256_file(C.resolve(p))) for p in (d["bars_path"], d["quotes_path"])]
    raw = dict(bar_rows=len(bars), quote_rows=len(quotes))
    for col in ("ts", "obs_ts"):
        if col in bars:
            bars[col] = pd.to_datetime(bars[col], utc=True)
    if "obs_ts" not in bars:
        bars["obs_ts"] = bars["ts"] + pd.Timedelta(minutes=1)
    for col in ("obs_ts", "quote_ts"):
        quotes[col] = pd.to_datetime(quotes[col], utc=True) if col in quotes else pd.NaT
    for col in ("bid_size", "ask_size"):
        if col not in quotes:
            quotes[col] = np.nan
    if "session" not in bars:
        bars["session"] = bars["ts"].dt.tz_convert("America/New_York").dt.strftime("%Y-%m-%d")
    if "session" not in quotes:
        quotes["session"] = quotes["obs_ts"].dt.tz_convert("America/New_York").dt.strftime("%Y-%m-%d")
    quotes["expiry"] = quotes["expiry"].astype(str).str[:10]
    quotes["multiplier"] = quotes.get("multiplier", d.get("multiplier", 100))
    quotes["underlying"] = quotes.get("underlying", "SPY")
    if "option_id" not in quotes:
        quotes["option_id"] = [option_id(e, r, k) for e, r, k in zip(quotes["expiry"], quotes["right"], quotes["strike"])]
    for col, val in (("vendor", d.get("vendor", "unknown")), ("feed", d.get("option_feed", "unknown")),
                     ("ts_convention", d.get("ts_convention", "declared in config"))):
        if col not in quotes:
            quotes[col] = val
    for col, val in (("vendor", d.get("vendor", "unknown")), ("feed", d.get("underlying_feed", "unknown"))):
        if col not in bars:
            bars[col] = val
    tier = d.get("tier", "quote snapshot approximation")
    notes = [f"files source: tier declared as '{tier}'"]
    if tier not in C.TIERS:
        raise ValueError(f"unknown tier {tier!r}; one of {C.TIERS}")
    if tier == "verified quote replay" and (quotes["quote_ts"].isna().all() or str(d.get("option_feed")) == "indicative"):
        tier = "quote snapshot approximation"
        notes.append("downgraded to 'quote snapshot approximation': indicative feed or no vendor quote timestamps")
    return finish(bars, quotes, tier, notes, inputs, raw, cfg, cal)


def load_fixture(cfg, cal):
    from . import fixtures
    bars, quotes = fixtures.generate(cfg["data"].get("fixture", {}))
    raw = dict(bar_rows=len(bars), quote_rows=len(quotes))
    inputs = [dict(path="<generated fixture>", sha256=C.stable_hash(cfg["data"].get("fixture", {})))]
    notes = ["SYNTHETIC FIXTURE: generated prices, not market data. For tests and the demo report only."]
    return finish(bars, quotes, "synthetic fixture", notes, inputs, raw, cfg, cal)


# --------------------------------------------------------------------------------------------- cleaning
def clean_bars(bars, cal):
    """Keep bars inside each real session [open, close); drop duplicate timestamps (first wins); sort."""
    if bars.empty:
        return bars.reindex(columns=BAR_COLS), {}
    stats = {}
    bars = bars.sort_values(["ts"], kind="stable")
    dup = bars.duplicated(subset=["ts"], keep="first")
    keep = []
    for day, g in bars[~dup].groupby("session"):
        s = dict(dup_bars=int(dup[bars["session"] == day].sum()), raw_bars=int((bars["session"] == day).sum()))
        try:
            is_session = cal.is_session(day)
        except ValueError as e:
            s.update(calendar="outside calendar", reason=str(e)); stats[day] = s; continue
        if not is_session:
            s.update(calendar="not a session"); stats[day] = s; continue
        o, c = cal.open_close(day)
        inside = g[(g["ts"] >= o) & (g["ts"] < c)]
        s.update(calendar="early close" if cal.is_early(day) else "full", outside_session=int(len(g) - len(inside)),
                 bars=int(len(inside)), expected=int((c - o) / pd.Timedelta(minutes=1)))
        stats[day] = s
        keep.append(inside)
    out = pd.concat(keep, ignore_index=True) if keep else bars.iloc[:0]
    floor = out["ts"] + pd.Timedelta(minutes=1)          # a bar is never visible before it has finished
    out["obs_ts"] = out["obs_ts"].fillna(floor)
    out["obs_ts"] = out["obs_ts"].where(out["obs_ts"] > floor, floor)
    return out.reindex(columns=BAR_COLS).reset_index(drop=True), stats


def classify_quotes(q, cfg, cal):
    """Add a `quality` column. Only 'ok' rows can ever be used for a fill."""
    locked_is_print = cfg["data"].get("treat_locked_as_trade_print", False)
    qual = np.full(len(q), "ok", dtype=object)
    bid, ask = q["bid"].astype(float).to_numpy(), q["ask"].astype(float).to_numpy()

    def mark(mask, why):
        m = mask & (qual == "ok")
        qual[m] = why
    mark(np.isnan(ask) | (ask <= 0), "no_ask")
    mark(np.isnan(bid) | (bid < 0), "invalid_bid")
    mark(bid > ask, "crossed")
    if locked_is_print:
        mark(bid == ask, "locked_or_trade_print")
    mark((q["expiry"].astype(str) != q["session"].astype(str)).to_numpy(), "not_same_day_expiry")
    stale = (q["obs_ts"] - q["quote_ts"]).dt.total_seconds().to_numpy(dtype=float, na_value=np.nan) > STALE_AFTER_S
    mark(stale, "stale")
    mark((q["quote_ts"] > q["obs_ts"]).to_numpy(dtype=bool, na_value=False), "quote_after_observation")
    inside = np.zeros(len(q), bool)
    for day, idx in q.groupby("session").groups.items():
        try:
            if not cal.is_session(day):
                continue
        except ValueError:
            continue
        o, c = cal.open_close(day)
        t = q.loc[idx, "obs_ts"]
        inside[q.index.get_indexer(idx)] = ((t > o) & (t <= c)).to_numpy()
    mark(~inside, "outside_session")
    dup = q.duplicated(subset=["option_id", "obs_ts"], keep="first").to_numpy()
    mark(dup, "duplicate")
    q = q.copy()
    q["quality"] = qual
    return q


def finish(bars, quotes, tier, notes, inputs, raw, cfg, cal):
    bars, bar_stats = clean_bars(bars, cal)
    quotes = quotes.reset_index(drop=True)
    quotes["strike"] = quotes["strike"].astype(float)
    for col in ("obs_ts", "quote_ts"):                  # always tz-aware UTC, even when every value is missing
        quotes[col] = pd.to_datetime(quotes[col], utc=True).astype("datetime64[ns, UTC]")
    quotes = classify_quotes(quotes, cfg, cal).reindex(columns=QUOTE_COLS)
    quotes = quotes.sort_values(["session", "option_id", "obs_ts"], kind="stable").reset_index(drop=True)
    ok = quotes[quotes["quality"] == "ok"]
    size_available = bool(len(ok)) and not (ok["bid_size"].isna().all() and ok["ask_size"].isna().all())
    raw["bar_stats"] = bar_stats
    raw["quote_quality"] = quotes["quality"].value_counts().to_dict()
    return Dataset(bars, quotes, tier, notes, inputs, raw, size_available, cal)


def load(cfg):
    ov = cfg.get("calendar_overrides", {}) or {}
    cal = Calendar(ov.get("holidays", ()), ov.get("early_closes", ()))
    src = cfg["data"]["source"]
    if src == "repo_live_json":
        return load_repo_live(cfg, cal)
    if src == "files":
        return load_files(cfg, cal)
    if src == "fixture":
        return load_fixture(cfg, cal)
    raise ValueError(f"unknown data.source {src!r}")
