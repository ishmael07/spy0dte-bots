"""Fills, fees, contract selection, quote hygiene, exits, one-position rule."""
import numpy as np
import pandas as pd
import pytest

from research.crowding import options
from research.crowding.calendar import Calendar

from .helpers import CAL, classified, events, quotes

D = "2026-12-10"            # EST day: open 14:30 UTC, close 21:00 UTC, hard exit 20:50 UTC


def sim(cfg, q, evs, horizon=15, arm="follow", cal=CAL):
    book = options.QuoteBook(classified(q, cfg))
    t, o = options.simulate_arm(arm, evs, book, cal, cfg, horizon)
    return pd.DataFrame(t), pd.DataFrame(o)


def test_brief_example_net_2370():
    # one contract bought at $1.20, sold at $1.45, $0.65 per side, no extra slippage -> $23.70
    assert options.pnl(1.20, 1.45, 100, 0.65, 0.0) == pytest.approx(23.70)
    # extra slippage hurts both sides: (1.43 - 1.22) * 100 - 1.30
    assert options.pnl(1.20, 1.45, 100, 0.65, 0.02) == pytest.approx(19.70)
    # sale price never below zero
    assert options.pnl(1.00, 0.01, 100, 0.65, 0.05) == pytest.approx(-106.30)   # sells at 0, buys at 1.05


def test_quote_before_order_delay_is_not_used(cfg):
    q = quotes([("C", 600, "2026-12-10T14:59:00Z", 1.0, 1.05), ("C", 600, "2026-12-10T15:01:30Z", 1.15, 1.20)])
    t, _ = sim(cfg, q, events([("e1", "2026-12-10T15:00:40Z", 600.0, 1)]))      # order eligible 15:01:40
    assert t.iloc[0].status == "skipped" and t.iloc[0].reason == "no_quote_in_entry_window"


def test_buys_at_ask_sells_at_bid_with_exact_dollars(cfg):
    q = quotes([("C", 600, "2026-12-10T14:59:30Z", 1.10, 1.20), ("C", 600, "2026-12-10T15:01:30Z", 1.15, 1.20),
                ("C", 600, "2026-12-10T15:16:40Z", 1.45, 1.50)])
    t, o = sim(cfg, q, events([("e1", "2026-12-10T15:00:00Z", 600.2, 1)]))
    r = t.iloc[0]
    assert r.status == "closed" and r.entry_ask == 1.20 and r.exit_bid == 1.45
    assert r.entry_obs_ts.startswith("2026-12-10T15:01:30")       # first quote at/after signal + 60s delay
    assert r.net_s0 == pytest.approx(23.70) and r.net_s2 == pytest.approx(19.70) and r.net_s5 == pytest.approx(13.70)
    assert list(o.side) == ["buy", "sell"] and list(o.price_rule) == ["ask", "bid"]


def test_same_timestamp_signal_fill_rejected(cfg):
    cfg["execution"]["signal_to_order_delay_s"] = 0
    sig = "2026-12-10T15:00:00Z"
    q = quotes([("C", 600, sig, 1.00, 1.05), ("C", 600, "2026-12-10T15:00:45Z", 1.02, 1.07),
                ("C", 600, "2026-12-10T15:16:00Z", 1.10, 1.15)])
    t, _ = sim(cfg, q, events([("e1", sig, 600.0, 1)]))
    assert t.iloc[0].entry_obs_ts.startswith("2026-12-10T15:00:45")
    q2 = quotes([("C", 600, sig, 1.00, 1.05)])
    t2, _ = sim(cfg, q2, events([("e1", sig, 600.0, 1)]))
    assert t2.iloc[0].status == "skipped"


def test_nearest_strike_with_lower_strike_tie_break(cfg):
    rows = []
    for k in (599, 600, 601, 602):
        rows += [("C", k, "2026-12-10T14:58:00Z", 1.0, 1.05), ("C", k, "2026-12-10T15:01:10Z", 1.0, 1.05),
                 ("C", k, "2026-12-10T15:16:20Z", 1.1, 1.15)]
    q = quotes(rows)
    t, _ = sim(cfg, q, events([("tie", "2026-12-10T15:00:00Z", 600.5, 1)]))
    assert t.iloc[0].strike == 600
    t, _ = sim(cfg, q, events([("near", "2026-12-10T15:00:00Z", 601.4, 1)]))
    assert t.iloc[0].strike == 601


def test_only_same_day_expiry_is_selectable(cfg):
    q = quotes([("C", 600, "2026-12-10T14:59:00Z", 1.0, 1.05, "2026-12-11"), ("C", 600, "2026-12-10T15:01:10Z", 1.0, 1.05, "2026-12-11"),
                ("C", 605, "2026-12-10T14:59:00Z", 0.2, 0.25), ("C", 605, "2026-12-10T15:01:10Z", 0.2, 0.25),
                ("C", 605, "2026-12-10T15:16:10Z", 0.3, 0.35)])
    c = classified(q, cfg)
    assert (c[c.expiry == "2026-12-11"].quality == "not_same_day_expiry").all()
    t, _ = sim(cfg, q, events([("e", "2026-12-10T15:00:00Z", 600.0, 1)]))
    assert t.iloc[0].strike == 605 and t.iloc[0].option_id.startswith("SPY261210C")   # tomorrow's 600 never substituted


def test_no_contract_observed_skips_with_reason(cfg):
    q = quotes([("C", 600, "2026-12-10T15:30:00Z", 1.0, 1.05)])           # only appears after the signal
    t, _ = sim(cfg, q, events([("e", "2026-12-10T15:00:00Z", 600.0, 1)]))
    assert t.iloc[0].status == "skipped" and t.iloc[0].reason == "no_same_day_contract_observed"


def test_quote_quality_classes(cfg):
    q = quotes([("C", 600, "2026-12-10T15:00:00Z", 1.10, 1.00),            # crossed
                ("C", 600, "2026-12-10T15:01:00Z", 1.00, 1.00),            # locked / back-filled trade print
                ("C", 600, "2026-12-10T15:02:00Z", 0.90, 0.0),             # no ask
                ("C", 600, "2026-12-10T15:03:00Z", 0.90, 0.95, None, "2026-12-10T14:55:00Z"),   # stale vendor time
                ("C", 600, "2026-12-10T22:00:00Z", 0.90, 0.95),            # after the close
                ("C", 600, "2026-12-10T15:04:00Z", 0.90, 0.95),
                ("C", 600, "2026-12-10T15:04:00Z", 0.91, 0.96)])           # duplicate obs time
    c = classified(q, cfg)
    assert list(c.quality) == ["crossed", "locked_or_trade_print", "no_ask", "stale", "outside_session", "ok", "duplicate"]


def test_crossed_and_wide_quotes_never_fill(cfg):
    q = quotes([("C", 600, "2026-12-10T14:59:00Z", 1.0, 1.05),
                ("C", 600, "2026-12-10T15:01:05Z", 1.10, 1.00),            # crossed -> excluded from the book
                ("C", 600, "2026-12-10T15:01:30Z", 0.50, 1.20),            # spread 0.70 > max(0.15, 0.35*0.85)
                ("C", 600, "2026-12-10T15:02:30Z", 1.00, 1.06),            # first acceptable
                ("C", 600, "2026-12-10T15:18:00Z", 1.20, 1.25)])
    t, _ = sim(cfg, q, events([("e", "2026-12-10T15:00:00Z", 600.0, 1)]))
    assert t.iloc[0].entry_ask == 1.06
    q2 = quotes([("C", 600, "2026-12-10T14:59:00Z", 1.0, 1.05), ("C", 600, "2026-12-10T15:01:30Z", 0.50, 1.20)])
    t2, _ = sim(cfg, q2, events([("e", "2026-12-10T15:00:00Z", 600.0, 1)]))
    assert t2.iloc[0].status == "skipped" and t2.iloc[0].reason == "spread_too_wide"


def test_missing_exit_is_unresolved_and_kept_at_conservative_bound(cfg):
    q = quotes([("C", 600, "2026-12-10T14:59:00Z", 1.0, 1.05), ("C", 600, "2026-12-10T15:01:10Z", 1.00, 1.20),
                ("C", 600, "2026-12-10T15:40:00Z", 1.30, 1.35)])            # only quote well after the exit window
    t, o = sim(cfg, q, events([("e", "2026-12-10T15:00:00Z", 600.0, 1)]))
    r = t.iloc[0]
    assert r.status == "unresolved" and r.reason == "missed_exit_no_quote"
    assert r.net_s0 == pytest.approx(-(1.20 * 100) - 1.30)
    assert r.late_exit_ts.startswith("2026-12-10T15:40") and r.late_exit_bid == 1.30   # reported, not used for P&L
    assert o.iloc[1].status == "missed"


def test_one_position_at_a_time(cfg):
    rows = [("C", 600, "2026-12-10T14:59:00Z", 1.0, 1.05)]
    for m in range(1, 60):
        rows.append(("C", 600, f"2026-12-10T15:{m:02d}:05Z", 1.0, 1.05))
    q = quotes(rows)
    evs = events([("a", "2026-12-10T15:00:00Z", 600.0, 1), ("b", "2026-12-10T15:05:00Z", 600.0, 1),
                  ("c", "2026-12-10T15:30:00Z", 600.0, 1)])
    t, _ = sim(cfg, q, evs)
    assert list(t.status) == ["closed", "skipped", "closed"] and t.iloc[1].reason == "position_open"


def test_half_day_exit_capped_at_hard_exit():
    from research.crowding import config as C
    import os
    cfg = C.load(os.path.join(C.ROOT, "configs", "crowding.yml"))
    d = "2026-11-27"                          # 1:00 pm ET close -> hard exit 12:50 ET = 17:50 UTC
    o, c = Calendar().open_close(d)
    assert (o.isoformat(), c.isoformat()) == ("2026-11-27T14:30:00+00:00", "2026-11-27T18:00:00+00:00")
    rows = [("P", 650, f"2026-11-27T17:{m:02d}:10Z", 1.0, 1.05) for m in range(29, 60)]
    q = quotes(rows, session=d)
    t, _ = sim(cfg, q, events([("e", "2026-11-27T17:30:00Z", 650.0, -1)], session=d), horizon=30)
    r = t.iloc[0]
    assert bool(r.exit_capped) and r.exit_due_ts.startswith("2026-11-27T17:50:00") and r.status == "closed"
    assert r.reason == "time_exit_capped"
