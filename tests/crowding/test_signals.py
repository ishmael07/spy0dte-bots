"""Votes, crowd score, events, bar hygiene, no look-ahead."""
import numpy as np
import pandas as pd
import pytest

from research.crowding import crowd, data, families, fixtures
from research.crowding.calendar import Calendar

CAL = Calendar()


@pytest.fixture(scope="module")
def fx_bars():
    bars, _ = fixtures.generate(dict(seed=3, start="2025-06-23", sessions=6))
    clean, _ = data.clean_bars(bars, CAL)
    return clean


def test_no_lookahead_votes_identical_on_truncated_data(fx_bars):
    full = families.compute_votes(fx_bars, CAL)
    vcols = [c for c in full.columns if c.startswith("v_")]
    days = sorted(fx_bars["session"].unique())
    o, _ = CAL.open_close(days[3])
    for cut in (o + pd.Timedelta(minutes=17), o + pd.Timedelta(minutes=95), o + pd.Timedelta(minutes=241)):
        part = families.compute_votes(fx_bars[fx_bars["obs_ts"] <= cut], CAL)
        a = full[full["decision_ts"] <= cut].set_index("ts")[vcols]
        b = part.set_index("ts")[vcols].loc[a.index]
        pd.testing.assert_frame_equal(a, b, check_exact=False, rtol=1e-12)
    assert full[vcols].notna().any().all()          # every variant produces votes on the fixture


def test_votes_only_use_completed_k_minute_bars(fx_bars):
    v = families.compute_votes(fx_bars, CAL)
    d = sorted(fx_bars["session"].unique())[2]
    o, _ = CAL.open_close(d)
    g = v[v.session == d].set_index("ts")
    # ORB15 is missing until the 15th one-minute bar has closed, and its range bar itself votes neutral
    assert g.loc[o + pd.Timedelta(minutes=13), "v_orb15_state"] != g.loc[o + pd.Timedelta(minutes=13), "v_orb15_state"]
    assert g.loc[o + pd.Timedelta(minutes=14), "v_orb15_state"] == 0
    # changing a bar's prices must not change any vote decided before that bar became visible
    t = o + pd.Timedelta(minutes=200)
    b2 = fx_bars.copy()
    m = b2["ts"] >= t
    b2.loc[m, ["open", "high", "low", "close"]] *= 1.05
    v2 = families.compute_votes(b2, CAL)
    vc = [c for c in v.columns if c.startswith("v_")]
    before = v["decision_ts"] < t + pd.Timedelta(minutes=1)
    pd.testing.assert_frame_equal(v.loc[before, vc], v2.loc[before, vc])


def score_of(rows, families_cfg, min_families=3):
    df = pd.DataFrame(rows)
    for c in ("session", "ts", "decision_ts", "k", "close", "vwap", "sess_open"):
        df[c] = 0
    df["session"] = "2026-12-10"
    return crowd.score(df, families_cfg, min_families)


def test_family_weighting_duplicates_do_not_create_consensus():
    fams = {"A": ["a1", "a2", "a3"], "B": ["b"], "C": ["c"]}
    s = score_of([dict(v_a1=1.0, v_a2=1.0, v_a3=1.0, v_b=-1.0, v_c=-1.0)], fams)
    assert s["score"].iloc[0] == pytest.approx(-1 / 3)          # not (3 - 2) / 5
    s = score_of([dict(v_a1=1.0, v_a2=-1.0, v_a3=np.nan, v_b=1.0, v_c=1.0)], fams)
    assert s["f_A"].iloc[0] == 0 and s["score"].iloc[0] == pytest.approx(2 / 3)


def test_missing_is_not_neutral_and_abstains_below_min_families():
    fams = {"A": ["a"], "B": ["b"], "C": ["c"], "D": ["d"]}
    s = score_of([dict(v_a=1.0, v_b=1.0, v_c=1.0, v_d=np.nan),          # 3 available, all up -> 1.0
                  dict(v_a=1.0, v_b=1.0, v_c=1.0, v_d=0.0),             # neutral counts -> 0.75
                  dict(v_a=1.0, v_b=1.0, v_c=np.nan, v_d=np.nan)], fams)  # 2 available -> abstain
    assert list(s["n_available"]) == [3, 4, 2]
    assert s["score"].iloc[0] == 1.0 and s["score"].iloc[1] == 0.75
    assert bool(s["abstain"].iloc[2]) and np.isnan(s["score"].iloc[2])
    assert s["participation"].iloc[1] == 1.0 and s["disagreement"].iloc[1] == 0


def test_events_threshold_flip_and_rearm():
    sc = pd.DataFrame(dict(session=["d"] * 9,
                           score=[0.5, 0.8, 0.9, 0.6, 0.8, 0.3, 0.8, -0.8, 0.8]))
    sc["abs_score"], sc["direction"], sc["abstain"] = sc["score"].abs(), np.sign(sc["score"]).astype(int), False
    e = crowd.events(sc, 0.75, 0.5)
    # fires at 0.8 (first), not at 0.9/0.8 (not re-armed: 0.6 stays above 0.5), fires after 0.3 re-arms,
    # fires on the direction flip, and fires again on the flip back
    assert list(e["event"]) == [False, True, False, False, False, False, True, True, True]


def test_duplicate_late_and_out_of_session_bars():
    d = "2026-11-27"                                   # half-day: close 13:00 ET (18:00 UTC)
    ts = pd.to_datetime(["2026-11-27T14:30:00Z", "2026-11-27T14:30:00Z", "2026-11-27T14:31:00Z",
                         "2026-11-27T14:32:00Z", "2026-11-27T18:05:00Z"], utc=True)
    b = pd.DataFrame(dict(session=d, ts=ts, open=[1, 9, 1, 1, 1.0], high=1.0, low=1.0, close=[1, 9, 1, 1, 1.0], volume=1.0,
                          obs_ts=ts + pd.Timedelta(minutes=1), vendor="t", feed="t"))
    b.loc[2, "obs_ts"] = pd.Timestamp("2026-11-27T14:35:00Z")        # bar 14:31 arrived late
    b.loc[3, "obs_ts"] = pd.Timestamp("2026-11-27T14:30:30Z")        # claims visibility before it finished -> clamped
    clean, st = data.clean_bars(b, CAL)
    assert len(clean) == 3 and clean["close"].iloc[0] == 1         # duplicate dropped (first wins), 18:05 bar dropped
    assert st[d]["dup_bars"] == 1 and st[d]["outside_session"] == 1 and st[d]["expected"] == 210
    assert clean["obs_ts"].iloc[2] == pd.Timestamp("2026-11-27T14:33:00Z")
    rows = families.decision_rows(clean, {d: CAL.open_close(d)[0]})
    # the 14:32 bar cannot be acted on before the late 14:31 bar is in
    assert list(rows["decision_ts"].dt.strftime("%H:%M:%S")) == ["14:31:00", "14:35:00", "14:35:00"]


def test_calendar_half_days_holidays_and_dst():
    assert not CAL.is_session("2026-11-26") and CAL.is_early("2026-11-27")
    assert CAL.open_close("2026-10-30")[0].isoformat() == "2026-10-30T13:30:00+00:00"   # EDT
    assert CAL.open_close("2026-11-02")[0].isoformat() == "2026-11-02T14:30:00+00:00"   # EST
    with pytest.raises(ValueError):
        CAL.is_session("2031-01-02")


def test_base_entries_are_in_session_changes_only():
    from research.crowding import backtest
    sig = pd.DataFrame(dict(session=["a"] * 4 + ["b"] * 3, et_hm=list("0123456"), close=1.0,
                            v_x=[1.0, 1.0, -1.0, 0.0, -1.0, np.nan, 1.0],
                            crowded=False, direction=0, in_entry_window=True))
    e = backtest.base_events(sig, "x", ["a", "b"])
    # a: first row skipped, flip to -1 at row 2; b: first row skipped, missing -> +1 at row 6
    assert list(e.index) == [2, 6] and list(e["direction"]) == [-1, 1]
