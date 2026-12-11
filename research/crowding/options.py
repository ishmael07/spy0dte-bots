"""One long call or put, same-day expiry, nearest-ATM strike, bought at the ask and sold at the bid.

Timeline for one trade (all UTC):
  signal_ts   decision time of the crowd event (the signal bar and all earlier bars were visible)
  order_ts    signal_ts + signal_to_order_delay_s
  entry       first 'ok' quote of the chosen contract with obs_ts > signal_ts and obs_ts >= order_ts, within
              max_entry_wait_s, that passes min_ask / spread / size rules. Never inside the signal bar.
  exit_due    entry obs_ts + horizon, capped at the hard exit (close - exit_buffer)
  exit        first 'ok' quote with obs_ts >= exit_due within max_exit_wait_s (and <= the session close).
              None found -> UNRESOLVED: kept in the denominator at a conservative bound (exit at $0, both fees).
Contract: right C for up / P for down; among same-day contracts of that right with an 'ok' quote observed in
(signal_ts - atm_lookback_s, signal_ts], the strike nearest the last SPY close; ties -> lower strike. If that contract
cannot be filled the trade is skipped with a reason; we never switch strikes or expiries afterwards.
"""
import numpy as np
import pandas as pd

NS = 1_000_000_000


def ts_ns(ts):
    return pd.Timestamp(ts).as_unit("ns").value


class QuoteBook:
    def __init__(self, quotes):
        ok = quotes[quotes["quality"] == "ok"]
        self.by_session = {}
        for day, g in ok.groupby("session"):
            contracts = {}
            for (right, strike), h in g.groupby(["right", "strike"]):
                h = h.sort_values("obs_ts", kind="stable")
                contracts[(right, float(strike))] = dict(
                    t=h["obs_ts"].dt.as_unit("ns").astype("int64").to_numpy(), bid=h["bid"].astype(float).to_numpy(),
                    ask=h["ask"].astype(float).to_numpy(), bsz=h["bid_size"].astype(float).to_numpy(),
                    asz=h["ask_size"].astype(float).to_numpy(), oid=h["option_id"].iloc[0],
                    mult=float(h["multiplier"].iloc[0]))
            self.by_session[day] = contracts

    def select(self, session, right, spot, signal_ts, lookback_s):
        hi = ts_ns(signal_ts)
        lo = hi - int(lookback_s * NS)
        best = None
        for (r, k), c in self.by_session.get(session, {}).items():
            if r != right:
                continue
            i = np.searchsorted(c["t"], hi, side="right") - 1          # last quote at or before the signal
            if i < 0 or c["t"][i] <= lo:
                continue
            key = (abs(k - spot), k)                                    # nearest, then lower strike
            if best is None or key < best[0]:
                best = (key, (r, k))
        return None if best is None else best[1]


def _fmt(ns):
    return pd.Timestamp(int(ns), tz="UTC").isoformat() if ns is not None else None


def try_entry(c, signal_ts, ex):
    """Returns (fill dict, None) or (None, reason)."""
    s_ns = ts_ns(signal_ts)
    o_ns = s_ns + int(ex["signal_to_order_delay_s"] * NS)
    last = o_ns + int(ex["max_entry_wait_s"] * NS)
    i = np.searchsorted(c["t"], o_ns, side="left")
    reason = "no_quote_in_entry_window"
    while i < len(c["t"]) and c["t"][i] <= last:
        if c["t"][i] <= s_ns:                                           # same-timestamp signal/fill: never
            i += 1
            reason = "quote_not_after_signal"
            continue
        bid, ask = c["bid"][i], c["ask"][i]
        mid = (bid + ask) / 2
        if ask < ex["min_ask"]:
            reason = "ask_below_min"
        elif ask - bid > max(ex["max_spread_abs"], ex["max_spread_pct_of_mid"] * mid):
            reason = "spread_too_wide"
        elif ex.get("require_size") and not np.isnan(c["asz"][i]) and c["asz"][i] < 1:
            reason = "no_visible_ask_size"
        else:
            return dict(i=i, t=int(c["t"][i]), bid=bid, ask=ask, ask_size=c["asz"][i], order_ns=o_ns), None
        i += 1
    return None, reason


def try_exit(c, due_ns, close_ns, ex):
    last = min(due_ns + int(ex["max_exit_wait_s"] * NS), close_ns)
    i = np.searchsorted(c["t"], due_ns, side="left")
    if i < len(c["t"]) and c["t"][i] <= last:
        return dict(i=i, t=int(c["t"][i]), bid=c["bid"][i], ask=c["ask"][i], bid_size=c["bsz"][i])
    return None


def late_mark(c, after_ns, close_ns):
    i = np.searchsorted(c["t"], after_ns, side="right")
    if i < len(c["t"]) and c["t"][i] <= close_ns:
        return dict(t=int(c["t"][i]), bid=c["bid"][i])
    return None


def pnl(entry_ask, exit_bid, mult, fee, slip):
    """Net dollars for one contract: buy at ask + slip, sell at max(bid - slip, 0), fee on each side."""
    entry_px = entry_ask + slip
    exit_px = max(exit_bid - slip, 0.0)
    return round((exit_px - entry_px) * mult - 2 * fee, 6)


def conservative_loss(entry_ask, mult, fee, slip):
    return round(-(entry_ask + slip) * mult - 2 * fee, 6)


def simulate_arm(arm, evs, book, cal, cfg, horizon_min):
    """evs: DataFrame with event_id, session, decision_ts, spot, direction (+1 call / -1 put / 0 = no trade).
    One position at a time: an event while a position is open is skipped ('position_open').
    Returns (trades rows, order rows)."""
    ex, se = cfg["execution"], cfg["session"]
    fee, grid = ex["fee_per_contract_side"], ex["slippage_grid"]
    trades, orders = [], []
    busy_until, busy_session = None, None
    for e in evs.sort_values("decision_ts", kind="stable").itertuples(index=False):
        o_utc, c_utc = cal.open_close(e.session)
        hard_ns, close_ns = ts_ns(c_utc - pd.Timedelta(minutes=se["exit_buffer_min"])), ts_ns(c_utc)
        row = dict(arm=arm, horizon_min=horizon_min, event_id=e.event_id, session=e.session,
                   signal_ts=pd.Timestamp(e.decision_ts).isoformat(), direction=int(e.direction), spot=float(e.spot),
                   status="", reason="", right="", strike=np.nan, option_id="", order_ts="", entry_obs_ts="", entry_bid=np.nan,
                   entry_ask=np.nan, exit_due_ts="", exit_obs_ts="", exit_bid=np.nan, exit_ask=np.nan,
                   exit_capped=False, late_exit_ts="", late_exit_bid=np.nan, mult=np.nan, fees=np.nan)
        for s in grid:
            row[f"net_s{int(round(s * 100))}"] = np.nan
        if e.direction == 0:
            row.update(status="skipped", reason="no_direction")
            trades.append(row); continue
        if busy_session == e.session and busy_until is not None and ts_ns(e.decision_ts) < busy_until:
            row.update(status="skipped", reason="position_open")
            trades.append(row); continue
        right = "C" if e.direction > 0 else "P"
        key = book.select(e.session, right, e.spot, e.decision_ts, ex["atm_lookback_s"])
        if key is None:
            row.update(status="skipped", reason="no_same_day_contract_observed", right=right)
            trades.append(row); continue
        c = book.by_session[e.session][key]
        row.update(right=right, strike=key[1], option_id=c["oid"], mult=c["mult"])
        fill, why = try_entry(c, e.decision_ts, ex)
        row["order_ts"] = _fmt(ts_ns(e.decision_ts) + int(ex["signal_to_order_delay_s"] * NS))
        orders.append(dict(arm=arm, horizon_min=horizon_min, event_id=e.event_id, side="buy", option_id=c["oid"],
                           eligible_ts=row["order_ts"], fill_obs_ts=_fmt(fill["t"]) if fill else "",
                           bid=fill["bid"] if fill else np.nan, ask=fill["ask"] if fill else np.nan,
                           price_rule="ask", status="filled" if fill else "not_filled", reason=why or ""))
        if fill is None:
            row.update(status="skipped", reason=why)
            trades.append(row); continue
        due = fill["t"] + int(horizon_min * 60 * NS)
        capped = due > hard_ns
        due = min(due, hard_ns)
        row.update(entry_obs_ts=_fmt(fill["t"]), entry_bid=fill["bid"], entry_ask=fill["ask"],
                   exit_due_ts=_fmt(due), exit_capped=bool(capped), fees=2 * fee)
        xf = try_exit(c, due, close_ns, ex)
        orders.append(dict(arm=arm, horizon_min=horizon_min, event_id=e.event_id, side="sell", option_id=c["oid"],
                           eligible_ts=_fmt(due), fill_obs_ts=_fmt(xf["t"]) if xf else "",
                           bid=xf["bid"] if xf else np.nan, ask=xf["ask"] if xf else np.nan, price_rule="bid",
                           status="filled" if xf else "missed", reason="" if xf else "no_quote_in_exit_window"))
        if xf is None:
            lm = late_mark(c, due + int(ex["max_exit_wait_s"] * NS), close_ns)
            row.update(status="unresolved", reason="missed_exit_no_quote")
            if lm:
                row.update(late_exit_ts=_fmt(lm["t"]), late_exit_bid=lm["bid"])
            for s in grid:
                row[f"net_s{int(round(s * 100))}"] = conservative_loss(fill["ask"], c["mult"], fee, s)
            busy_until, busy_session = close_ns, e.session                 # stuck for the rest of the session
            trades.append(row); continue
        row.update(status="closed", reason="exit_bid_zero" if xf["bid"] <= 0 else ("time_exit_capped" if capped else "time_exit"),
                   exit_obs_ts=_fmt(xf["t"]), exit_bid=xf["bid"], exit_ask=xf["ask"])
        for s in grid:
            row[f"net_s{int(round(s * 100))}"] = pnl(fill["ask"], xf["bid"], c["mult"], fee, s)
        busy_until, busy_session = xf["t"], e.session
        trades.append(row)
    return trades, orders
