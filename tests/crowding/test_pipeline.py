"""End to end on the synthetic fixture, reproducibility, and the two file loaders."""
import json
import os

import numpy as np
import pandas as pd
import pytest

from research.crowding import __main__ as cli
from research.crowding import backtest, data, fixtures

ARTIFACTS = ("manifest.json", "coverage.csv", "signals.parquet", "orders_simulated.csv", "trades.csv", "summary.json",
             "report.html")


def test_fixture_end_to_end_and_reproducible(small_fixture_cfg, tmp_path):
    a = backtest.run(small_fixture_cfg, str(tmp_path / "a"), "fx", sensitivity=False)
    b = backtest.run(small_fixture_cfg, str(tmp_path / "b"), "fx", sensitivity=False)
    for f in ARTIFACTS:
        assert os.path.exists(os.path.join(a, f)), f
    for f in ("trades.csv", "orders_simulated.csv", "coverage.csv", "summary.json"):
        assert open(os.path.join(a, f)).read() == open(os.path.join(b, f)).read(), f"{f} not reproducible"
    pd.testing.assert_frame_equal(pd.read_parquet(os.path.join(a, "signals.parquet")),
                                  pd.read_parquet(os.path.join(b, "signals.parquet")))
    ma, mb = (json.load(open(os.path.join(x, "manifest.json"))) for x in (a, b))
    ma.pop("created_at_utc"); mb.pop("created_at_utc")
    assert ma == mb

    S = json.load(open(os.path.join(a, "summary.json")))
    assert S["tier"] == "synthetic fixture" and S["gates"]["verdict"].startswith("SYNTHETIC FIXTURE")
    assert "2025-07-03" in S["sessions"]["eligible"] and "2025-07-04" not in S["sessions"]["found"]
    T = pd.read_csv(os.path.join(a, "trades.csv"))
    assert {"follow", "fade", "trend_only", "placebo_r00"} <= set(T["arm"])
    assert (T[T.status == "closed"].groupby(["arm", "horizon_min", "session"]).size() > 0).any()
    # one position at a time inside every arm
    for (arm, h), g in T[T.status.isin(["closed", "unresolved"])].groupby(["arm", "horizon_min"]):
        g = g.sort_values("signal_ts")
        ent = pd.to_datetime(g["entry_obs_ts"]).to_numpy()
        ext = pd.to_datetime(g["exit_obs_ts"].replace("", np.nan)).to_numpy()
        for i in range(1, len(g)):
            if g["session"].iloc[i] == g["session"].iloc[i - 1] and not pd.isna(ext[i - 1]):
                assert pd.to_datetime(g["signal_ts"].iloc[i]) >= ext[i - 1], (arm, h)
    # every fill is strictly after its signal, and entries never use a mid price
    f = T[T.status == "closed"]
    assert (pd.to_datetime(f["entry_obs_ts"]) > pd.to_datetime(f["signal_ts"])).all()
    assert np.allclose(f["net_s0"], (f["exit_bid"] - f["entry_ask"]) * 100 - 2 * 0.65)
    html = open(os.path.join(a, "report.html")).read()
    assert "SYNTHETIC FIXTURE" in html and "http://" not in html.replace("http://www.w3.org/2000/svg", "")
    sig = pd.read_parquet(os.path.join(a, "signals.parquet"))
    assert {"n_available", "participation", "disagreement", "abs_score", "direction", "event", "v_orb15_state"} <= set(sig.columns)


def test_cli_report_rebuilds(small_fixture_cfg, tmp_path):
    out = backtest.run(small_fixture_cfg, str(tmp_path / "r"), "fx", sensitivity=False)
    os.remove(os.path.join(out, "report.html"))
    assert cli.main(["report", "--run-dir", out]) == 0
    assert os.path.exists(os.path.join(out, "report.html"))


def test_files_loader_roundtrip(small_fixture_cfg, tmp_path):
    bars, quotes = fixtures.generate(dict(seed=5, start="2025-06-23", sessions=3))
    bars.to_parquet(tmp_path / "bars.parquet")
    quotes.drop(columns=["option_id"]).to_csv(tmp_path / "quotes.csv", index=False)
    cfg = dict(small_fixture_cfg)
    cfg["data"] = dict(source="files", bars_path=str(tmp_path / "bars.parquet"), quotes_path=str(tmp_path / "quotes.csv"),
                       tier="verified quote replay", vendor="test", option_feed="opra", treat_locked_as_trade_print=False)
    ds = data.load(cfg)
    assert ds.tier == "verified quote replay" and ds.size_available
    assert ds.quotes["obs_ts"].dt.tz is not None and len(ds.bars) == 3 * 390
    assert (ds.quotes["quality"] == "ok").mean() > 0.9
    cfg["data"]["option_feed"] = "indicative"
    assert data.load(cfg).tier == "quote snapshot approximation"         # indicative can never be NBBO


def test_repo_live_json_loader(cfg, tmp_path):
    d = "2026-12-10"
    json.dump({"C600": {"15:00": [1.0, 1.05], "15:01": [1.1, 1.1], "21:10": [0.0, 0.01]},
               "P600": {"15:00": [0.9, 0.95]}}, open(tmp_path / f"quotes_{d}.json", "w"))
    json.dump([dict(begins_at="2026-12-10T14:30:00Z", open_price="600", high_price="601", low_price="599",
                    close_price="600.5", volume=10, session="reg")], open(tmp_path / f"spy_1m_{d}.json", "w"))
    cfg["data"]["live_dir"] = str(tmp_path)
    ds = data.load(cfg)
    q = ds.quotes.set_index(["right", "strike", "obs_ts"])
    assert q.loc[("C", 600.0, pd.Timestamp("2026-12-10T15:02:00Z")), "quality"] == "ok"      # key 15:00 -> seen by 15:02
    assert q.loc[("C", 600.0, pd.Timestamp("2026-12-10T15:03:00Z")), "quality"] == "locked_or_trade_print"
    assert q.loc[("C", 600.0, pd.Timestamp("2026-12-10T21:12:00Z")), "quality"] == "outside_session"
    assert ds.tier == "quote snapshot approximation" and not ds.size_available
    assert ds.quotes["option_id"].iloc[0] == "SPY261210C00600000"


def test_doctor_runs_on_fixture(small_fixture_cfg, capsys):
    assert cli.doctor(small_fixture_cfg) == 0
    out = capsys.readouterr().out
    assert "synthetic fixture" in out and "2025-07-03" in out and "gate pre-check" in out
