"""Run the crowding experiment end to end and write the run folder.

Artifacts (runs/crowding/<run-id>/): manifest.json, coverage.csv, signals.parquet, orders_simulated.csv, trades.csv,
summary.json, report.html.
"""
import json
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from . import config as C
from . import crowd, data, families, options, stats
from .calendar import et_hm, et_minutes

CROWD_ARMS = ("follow", "fade")             # arms that trade the same crowd events


# ------------------------------------------------------------------------------------------------ coverage
def coverage(ds, cfg):
    cal, ev = ds.cal, cfg["evaluation"]
    q = ds.quotes
    rows = []
    sessions = sorted(set(ds.raw_counts["bar_stats"]) | set(q["session"].unique()))
    for d in sessions:
        bs = ds.raw_counts["bar_stats"].get(d, {})
        qd = q[q["session"] == d]
        r = dict(session=d, calendar=bs.get("calendar", ""), raw_bars=bs.get("raw_bars", 0), bars=bs.get("bars", 0),
                 expected_bars=bs.get("expected", 0), dup_bars=bs.get("dup_bars", 0),
                 bars_outside_session=bs.get("outside_session", 0), quotes_raw=int(len(qd)),
                 quotes_ok=int((qd["quality"] == "ok").sum()))
        for why, n in qd["quality"].value_counts().items():
            if why != "ok":
                r[f"excl_{why}"] = int(n)
        try:
            is_sess = cal.is_session(d)
        except ValueError:
            is_sess = False
        if not is_sess:
            r.update(calendar=r["calendar"] or "not a session", usable=False, reason="not an NYSE session")
            rows.append(r); continue
        o, c = cal.open_close(d)
        hard = c - pd.Timedelta(minutes=cfg["session"]["exit_buffer_min"])
        cut = hard - pd.Timedelta(minutes=cfg["session"]["entry_cutoff_min_before_hard_exit"])
        r.update(open_et=et_hm(o), close_et=et_hm(c), hard_exit_et=et_hm(hard), entry_cutoff_et=et_hm(cut),
                 early_close=cal.is_early(d))
        r["bar_coverage"] = round(r["bars"] / r["expected_bars"], 4) if r["expected_bars"] else 0.0
        b = ds.bars[ds.bars["session"] == d]
        nb = int((hard - o) / pd.Timedelta(minutes=5))
        bucket_cov = np.zeros(nb, bool)
        if len(b) and len(qd):
            bk = ((b["ts"] - o) / pd.Timedelta(minutes=5)).astype(int)
            spot = b.groupby(bk)["close"].last()
            ok = qd[qd["quality"] == "ok"]
            qb = ((ok["obs_ts"] - o) / pd.Timedelta(minutes=5)).astype(int)
            near = (ok["strike"] - qb.map(spot)).abs() <= 1.5
            has = ok[near.fillna(False).to_numpy()].assign(b=qb[near.fillna(False).to_numpy()]).groupby(["b", "right"]).size().unstack(fill_value=0)
            for i in range(nb):
                bucket_cov[i] = i in has.index and has.loc[i].get("C", 0) > 0 and has.loc[i].get("P", 0) > 0
        r["quote_coverage"] = round(float(bucket_cov.mean()), 4) if nb else 0.0
        run = longest = 0
        for x in bucket_cov:
            run = 0 if x else run + 1
            longest = max(longest, run)
        r["longest_quote_gap_min"] = int(longest * 5)
        first_ok = qd[qd["quality"] == "ok"]["obs_ts"]
        r["first_ok_quote_et"] = et_hm(first_ok.min()) if len(first_ok) else ""
        r["last_ok_quote_et"] = et_hm(first_ok.max()) if len(first_ok) else ""
        for h in range(9, 16):
            idx = [i for i in range(nb) if (o + pd.Timedelta(minutes=5 * i)).tz_convert("America/New_York").hour == h]
            r[f"cov_{h:02d}h"] = round(float(bucket_cov[idx].mean()), 3) if idx else None
        reasons = []
        if r["bar_coverage"] < ev["bar_coverage_min"]:
            reasons.append(f"underlying bars {r['bar_coverage']:.0%} < {ev['bar_coverage_min']:.0%}")
        if r["quote_coverage"] < ev["coverage_min_session"]:
            reasons.append(f"near-ATM quote coverage {r['quote_coverage']:.0%} < {ev['coverage_min_session']:.0%}")
        r["usable"] = not reasons
        r["reason"] = "; ".join(reasons)
        rows.append(r)
    return pd.DataFrame(rows)


# ------------------------------------------------------------------------------------------------ signals
def build_signals(ds, cfg, threshold=None, rearm=None):
    cr = cfg["crowd"]
    votes = families.compute_votes(ds.bars, ds.cal, C.variants(cfg))
    sc = crowd.score(votes, cr["families"], cr["min_families"])
    win = crowd.entry_window(sc, ds.cal, cfg)
    sig = crowd.events(sc, cr["threshold"] if threshold is None else threshold,
                       cr["rearm_below"] if rearm is None else rearm, win)
    sig["et_hm"] = [et_hm(t) for t in sig["decision_ts"]]
    sig["window"] = np.where([et_minutes(t) < _hm(cfg["session"]["morning_end_et"]) for t in sig["decision_ts"]],
                             "morning", "afternoon")
    return sig


def _hm(s):
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def event_table(sig, eligible, prefix="crowd"):
    e = sig[sig["event"] & sig["in_entry_window"] & sig["session"].isin(eligible)].copy()
    e["event_id"] = [f"{prefix}|{s}|{h}" for s, h in zip(e["session"], e["et_hm"])]
    e["spot"] = e["close"]
    return e


def base_events(sig, variant, eligible):
    """A base strategy's own entries: inside a session its vote turns to +1/-1 from 0, missing or the opposite.
    The session's first minute is never an entry (the state carried over from yesterday is not a new signal)."""
    v = sig[f"v_{variant}"]
    prev = v.groupby(sig["session"]).shift(1)
    first = sig["session"].ne(sig["session"].shift(1))
    trig = v.isin([1.0, -1.0]) & (prev.isna() | (prev != v)) & ~first
    e = sig[trig & sig["in_entry_window"] & sig["session"].isin(eligible)].copy()
    e["direction"] = e[f"v_{variant}"].astype(int)
    e["event_id"] = [f"{variant}|{s}|{h}" for s, h in zip(e["session"], e["et_hm"])]
    e["spot"] = e["close"]
    e["crowd_agrees"] = e["crowded"] & (e["direction"] == sig.loc[e.index, "direction"])
    return e


def trend_events(sig, eligible, cfg):
    """Independent trend-only baseline on a fixed ET schedule (see config baselines.trend_only)."""
    b = cfg["baselines"]["trend_only"]
    first, every, thr = _hm(b["first_et"]), b["every_min"], b["min_move_pct"] / 100
    m = np.array([et_minutes(t) for t in sig["decision_ts"]])
    on = (m >= first) & ((m - first) % every == 0) & sig["in_entry_window"].to_numpy() & sig["session"].isin(eligible).to_numpy()
    e = sig[on].copy()
    mv = e["close"] / e["sess_open"] - 1
    e["direction"] = np.where(mv >= thr, 1, np.where(mv <= -thr, -1, 0))
    e["event_id"] = [f"trend|{s}|{h}" for s, h in zip(e["session"], e["et_hm"])]
    e["spot"] = e["close"]
    return e


def placebo_events(sig, ev, eligible, seed, rep):
    """Same session and same 30-minute ET bucket as each real event; random minute + random direction."""
    rng = np.random.default_rng([seed, rep])
    pool = sig[sig["in_entry_window"] & sig["session"].isin(eligible)].copy()
    pool["tb"] = [et_minutes(t) // 30 for t in pool["decision_ts"]]
    groups = pool.groupby(["session", "tb"]).indices
    out = []
    for e in ev.itertuples():
        idx = groups.get((e.session, et_minutes(e.decision_ts) // 30))
        if idx is None or not len(idx):
            continue
        r = pool.iloc[int(rng.choice(idx))]
        out.append(dict(event_id=f"placebo{rep}|{e.event_id}", session=r["session"], decision_ts=r["decision_ts"],
                        spot=r["close"], direction=int(rng.choice([-1, 1])), window=r["window"], abs_score=np.nan))
    return pd.DataFrame(out, columns=["event_id", "session", "decision_ts", "spot", "direction", "window", "abs_score"])


# ------------------------------------------------------------------------------------------------ forward returns
def forward_returns(sig, horizons):
    key = sig[["session", "ts", "close"]]
    out = {}
    for h in horizons:
        fut = key.assign(ts=key["ts"] - pd.Timedelta(minutes=h)).rename(columns={"close": f"c{h}"})
        m = sig[["session", "ts"]].merge(fut, on=["session", "ts"], how="left")
        out[h] = (m[f"c{h}"].to_numpy() / sig["close"].to_numpy() - 1) * sig["direction"].to_numpy()
    return out


# ------------------------------------------------------------------------------------------------ main
def run(cfg, run_dir=None, run_id=None, write=True, sensitivity=True):
    ds = data.load(cfg)
    ex, ev = cfg["execution"], cfg["evaluation"]
    cov = coverage(ds, cfg)
    eligible = sorted(cov.loc[cov.get("usable", pd.Series(dtype=bool)).fillna(False).astype(bool), "session"]) if len(cov) else []
    dev, hold, folds = stats.split(eligible, ev["holdout_fraction"], ev["walkforward_test_sessions"],
                                   ev["walkforward_purge_sessions"])
    period = {s: "dev" for s in dev} | {s: "holdout" for s in hold}
    sig = build_signals(ds, cfg)
    sig["session_eligible"] = sig["session"].isin(eligible)
    sig["period"] = sig["session"].map(period).fillna("excluded")
    fwd = forward_returns(sig, ex["forward_return_horizons_min"])
    for h, v in fwd.items():
        sig[f"fwd{h}_signed_bps"] = np.round(v * 1e4, 3)

    book = options.QuoteBook(ds.quotes)
    evs = event_table(sig, eligible)
    horizons = [ex["primary_horizon_min"]] + list(ex["secondary_horizons_min"])
    trades, orders = [], []

    def add(arm, e, h):
        t, o = options.simulate_arm(arm, e, book, ds.cal, cfg, h)
        trades.extend(t); orders.extend(o)

    for h in horizons:
        add("follow", evs, h)
        add("fade", evs.assign(direction=-evs["direction"]), h)
    P = ex["primary_horizon_min"]
    add("trend_only", trend_events(sig, eligible, cfg), P)
    for rep in range(ev["placebo_reps"]):
        add(f"placebo_r{rep:02d}", placebo_events(sig, evs, eligible, ev["seed"], rep), P)
    for v in C.variants(cfg):
        be = base_events(sig, v, eligible)
        add(f"base:{v}", be, P)
        add(f"base+crowd:{v}", be[be["crowd_agrees"]], P)

    T = pd.DataFrame(trades)
    O = pd.DataFrame(orders)
    T = T.merge(evs[["event_id", "abs_score"]], on="event_id", how="left")      # crowd strength (crowd arms only)
    morning_end = _hm(cfg["session"]["morning_end_et"])
    T["window"] = ["morning" if et_minutes(pd.Timestamp(s)) < morning_end else "afternoon" for s in T["signal_ts"]]
    T["period"] = T["session"].map(period).fillna("excluded")
    T["et_hm"] = [et_hm(pd.Timestamp(s)) for s in T["signal_ts"]]
    filled = T["status"].isin(["closed", "unresolved"])
    # common samples: crowd events where follow AND fade both filled (per horizon); base pairs where both filled
    T["common"] = False
    for h in horizons:
        fl = set(T.loc[(T.arm == "follow") & (T.horizon_min == h) & filled, "event_id"])
        fa = set(T.loc[(T.arm == "fade") & (T.horizon_min == h) & filled, "event_id"])
        m = T["arm"].isin(CROWD_ARMS) & (T.horizon_min == h) & T["event_id"].isin(fl & fa)
        T.loc[m, "common"] = True
    for v in C.variants(cfg):
        a = set(T.loc[(T.arm == f"base:{v}") & filled, "event_id"])
        b = set(T.loc[(T.arm == f"base+crowd:{v}") & filled, "event_id"])
        T.loc[T["arm"].isin([f"base:{v}", f"base+crowd:{v}"]) & T["event_id"].isin(a & b), "common"] = True

    summary = summarize(cfg, ds, cov, sig, T, eligible, dev, hold, folds, P)
    if sensitivity:
        summary["threshold_sensitivity_dev_only"] = threshold_sensitivity(ds, cfg, book, dev, P)
    labels = run_labels(ds, cfg)
    summary["labels"] = labels
    if not write:
        return dict(summary=summary, trades=T, orders=O, signals=sig, coverage=cov)
    return write_run(cfg, ds, cov, sig, T, O, summary, run_dir, run_id, dev, hold, folds)


def run_labels(ds, cfg):
    lab = [ds.tier.upper()]
    if ds.tier != "synthetic fixture" and not ds.size_available:
        lab.append("SIZE UNAVAILABLE — EXPLORATORY")
    if cfg["data"].get("option_feed") == "indicative":
        lab.append("INDICATIVE QUOTES — NOT NBBO")
    lab.append("RESEARCH / PAPER SIMULATION ONLY")
    return lab


def threshold_sensitivity(ds, cfg, book, dev, P):
    """Development sessions only. Diagnostic: the frozen threshold is NOT re-chosen from this."""
    out, hs = [], cfg["execution"]["headline_slippage"]
    col = f"net_s{int(round(hs * 100))}"
    for thr in cfg["crowd"]["sensitivity_thresholds"]:
        rearm = min(cfg["crowd"]["rearm_below"], thr - 0.125)
        sig = build_signals(ds, cfg, threshold=thr, rearm=rearm)
        e = event_table(sig, dev)
        row = dict(threshold=thr, rearm_below=rearm, events=int(len(e)))
        for arm, sgn in (("follow", 1), ("fade", -1)):
            t, _ = options.simulate_arm(arm, e.assign(direction=sgn * e["direction"]), book, ds.cal, cfg, P)
            t = pd.DataFrame(t)
            m = stats.metrics(t, col) if len(t) else {}
            row[f"{arm}_filled"] = m.get("filled", 0)
            row[f"{arm}_exp_per_trade"] = m.get("exp_per_trade")
        out.append(row)
    return out


def summarize(cfg, ds, cov, sig, T, eligible, dev, hold, folds, P):
    ex, ev = cfg["execution"], cfg["evaluation"]
    hs = ex["headline_slippage"]
    hcol = f"net_s{int(round(hs * 100))}"
    reps, seed = ev["bootstrap_reps"], ev["seed"]
    scopes = {"dev": dev, "holdout": hold, "all": eligible}
    real_arms = sorted(a for a in T["arm"].unique() if not a.startswith("placebo_r"))
    table = []
    for arm in real_arms + ["placebo_pooled", "no_trade"]:
        if arm == "no_trade":
            A = T[(T.arm == "follow") & (T.horizon_min == P)].assign(arm="no_trade", status="no_trade")
        elif arm == "placebo_pooled":
            A = T[T["arm"].str.startswith("placebo_r")]
        else:
            A = T[T.arm == arm]
        for h in sorted(A["horizon_min"].unique()):
            for sc_name, sess in scopes.items():
                for win in ("all", "morning", "afternoon"):
                    for sample in ("full", "common"):
                        X = A[(A.horizon_min == h) & A["session"].isin(sess)]
                        if win != "all":
                            X = X[X["window"] == win]
                        if sample == "common":
                            if arm in ("placebo_pooled", "no_trade"):
                                continue
                            X = X[X["common"]]
                        for s in ex["slippage_grid"]:
                            col = f"net_s{int(round(s * 100))}"
                            if arm == "no_trade":
                                m = dict(events=int(len(X)), filled=0, skipped=0, unresolved=0, total=0.0, exp_per_trade=0.0,
                                         net_per_event=0.0, win_rate=None, avg_win=None, avg_loss=None, profit_factor=None,
                                         max_drawdown=0.0, sessions=int(X["session"].nunique()))
                            else:
                                m = stats.metrics(X, col)
                            r = dict(arm=arm, horizon_min=int(h), scope=sc_name, window=win, sample=sample, slippage=s,
                                     primary=bool(h == P), **m)
                            if s == hs and arm != "no_trade":
                                r["ci"] = stats.cluster_boot_mean(X, col, reps, seed)
                            table.append(r)

    def pick(arm, scope, h=P, win="all", sample="full", s=hs):
        for r in table:
            if (r["arm"], r["scope"], r["horizon_min"], r["window"], r["sample"], r["slippage"]) == (arm, scope, h, win, sample, s):
                return r
        return None

    # paired: crowd-filtered base vs unchanged base; follow vs fade (common, per session); follow/fade vs trend_only
    paired = []
    for scope, sess in scopes.items():
        for v in C.variants(cfg):
            a, b = T[T.arm == f"base+crowd:{v}"], T[T.arm == f"base:{v}"]
            r = stats.paired_session_diff(a, b, hcol, reps, seed, sess)
            paired.append(dict(scope=scope, comparison=f"base+crowd:{v} − base:{v}", **(r or {})))
        for x, y in (("follow", "fade"), ("follow", None), ("fade", None), ("follow", "trend_only"), ("fade", "trend_only")):
            common = y != "trend_only"                 # trend_only trades its own schedule -> session totals, full sample
            a = T[(T.arm == x) & (T.horizon_min == P) & (T["common"] if common else True)]
            b = T[(T.arm == y) & (T.horizon_min == P) & (T["common"] if common else True)] if y else None
            r = stats.paired_session_diff(a, b, hcol, reps, seed, sess)
            paired.append(dict(scope=scope, comparison=f"{x} − {y or 'no_trade'} ({'common' if common else 'full'} sample, per session)", **(r or {})))

    # placebo distribution
    plc = []
    for rep_arm in sorted(a for a in T["arm"].unique() if a.startswith("placebo_r")):
        for scope, sess in scopes.items():
            X = T[(T.arm == rep_arm) & T["session"].isin(sess)]
            m = stats.metrics(X, hcol)
            plc.append(dict(rep=rep_arm, scope=scope, exp_per_trade=m["exp_per_trade"], filled=m["filled"]))
    plc_df = pd.DataFrame(plc)
    placebo = {}
    for scope in scopes:
        x = plc_df[plc_df.scope == scope]["exp_per_trade"].dropna().to_numpy(float) if len(plc_df) else np.array([])
        placebo[scope] = dict(reps=int(len(x)), mean=stats._num(x.mean()) if len(x) else None,
                              p05=stats._num(np.percentile(x, 5)) if len(x) else None,
                              p95=stats._num(np.percentile(x, 95)) if len(x) else None)

    # sensitivities
    sens = {}
    for arm in ("follow", "fade", "trend_only"):
        for scope, sess in scopes.items():
            X = T[(T.arm == arm) & (T.horizon_min == P) & T["session"].isin(sess)]
            sens[f"{arm}|{scope}"] = dict(cost={f"{s:.2f}": stats.metrics(X, f"net_s{int(round(s * 100))}")["exp_per_trade"]
                                               for s in ex["slippage_grid"]},
                                          exclude_best_day=stats.exclude_best_day(X, hcol),
                                          fee_per_side=ex["fee_per_contract_side"])

    # forward-return diagnostics at events (SPY only, not options)
    E = sig[sig["event"] & sig["in_entry_window"] & sig["session_eligible"]]
    fwd = []
    for scope, sess in scopes.items():
        X = E[E["session"].isin(sess)]
        for h in ex["forward_return_horizons_min"]:
            x = X[f"fwd{h}_signed_bps"].dropna().to_numpy(float)
            fwd.append(dict(scope=scope, horizon_min=h, n=int(len(x)), mean_bps=stats._num(x.mean()) if len(x) else None,
                            hit_rate=stats._num((x > 0).mean()) if len(x) else None))

    # heatmaps (ET 30-min buckets)
    tb = lambda ts: f"{(et_minutes(ts) // 30) * 30 // 60:02d}:{(et_minutes(ts) // 30) * 30 % 60:02d}"
    allrows = sig[sig["session_eligible"] & ~sig["abstain"] & (sig["direction"] != 0)].copy()
    allrows["tb"] = [tb(t) for t in allrows["decision_ts"]]
    allrows["sb"] = pd.cut(allrows["abs_score"], [0, 0.25, 0.5, 0.75, 0.875, 1.0001], right=False,
                           labels=["0–.25", ".25–.5", ".5–.75", ".75–.875", ".875–1"]).astype(str)
    hm_fwd = allrows.groupby(["sb", "tb"])[f"fwd{P}_signed_bps"].agg(["mean", "count"]).reset_index()
    F = T[(T.arm == "follow") & (T.horizon_min == P) & T["status"].isin(["closed", "unresolved"])].copy()
    F["tb"] = [tb(pd.Timestamp(s)) for s in F["signal_ts"]]
    F["sb"] = pd.cut(F["abs_score"], [0.75, 0.875, 1.0001], right=False, labels=[".75–.875", ".875–1"]).astype(str)
    hm_follow = F.groupby(["period", "sb", "tb"])[hcol].agg(["mean", "count"]).reset_index() if len(F) else pd.DataFrame()

    # regimes (ex-post, descriptive only)
    reg = {}
    for d, b in ds.bars[ds.bars["session"].isin(eligible)].groupby("session"):
        o, c, hi, lo = b["open"].iloc[0], b["close"].iloc[-1], b["high"].max(), b["low"].min()
        reg[d] = dict(ret=c / o - 1, rng=(hi - lo) / o, trendiness=abs(c - o) / max(hi - lo, 1e-9))
    med = np.median([r["rng"] for r in reg.values()]) if reg else 0
    regime = {d: ("trend day" if r["trendiness"] >= 0.5 else "range day") + (" / wide range" if r["rng"] >= med else " / narrow range")
              for d, r in reg.items()}
    reg_rows = []
    for arm in ("follow", "fade", "trend_only"):
        X = T[(T.arm == arm) & (T.horizon_min == P) & T["status"].isin(["closed", "unresolved"])]
        for (rg, per), g in X.assign(regime=X["session"].map(regime)).groupby(["regime", "period"]):
            reg_rows.append(dict(arm=arm, regime=rg, period=per, trades=int(len(g)), total=stats._num(g[hcol].sum()),
                                 exp_per_trade=stats._num(g[hcol].mean())))

    # walk-forward stability (no parameters are fit; frozen config on consecutive development blocks)
    wf = []
    for f in folds:
        r = dict(fold=f["fold"], test_from=f["test"][0], test_to=f["test"][-1], n_test=len(f["test"]),
                 train_sessions=len(f["train"]), purged=f["purged"])
        for arm in ("follow", "fade"):
            m = stats.metrics(T[(T.arm == arm) & (T.horizon_min == P) & T["session"].isin(f["test"])], hcol)
            r[f"{arm}_filled"], r[f"{arm}_exp"], r[f"{arm}_total"] = m["filled"], m["exp_per_trade"], m["total"]
        wf.append(r)

    # skip reasons
    skips = T[T["status"] != "closed"].groupby(["arm", "horizon_min", "status", "reason"]).size().reset_index(name="n")
    skips = skips[~skips["arm"].str.startswith("placebo_r")]

    # evidence gates (strict: holdout only)
    matched = int(T[(T.arm == "follow") & (T.horizon_min == P) & T["common"] & T["session"].isin(hold)].shape[0])
    primary = {a: dict(exp=(pick(a, "holdout") or {}).get("exp_per_trade"), ci=(pick(a, "holdout") or {}).get("ci"))
               for a in ("follow", "fade")}
    g = stats.gates(ev["gates"], len(eligible), len(hold), matched, ds.tier, ds.size_available, primary)

    excl = cov[~cov["usable"].fillna(False).astype(bool)][["session", "reason"]] if len(cov) else pd.DataFrame()
    by_date = T[T["arm"].isin(CROWD_ARMS + ("trend_only",)) & (T.horizon_min == P) & T["status"].isin(["closed", "unresolved"])] \
        .groupby(["arm", "session"])[hcol].agg(["sum", "count"]).reset_index()
    return dict(
        experiment=cfg["experiment"], rules_version=cfg["rules_version"], tier=ds.tier, size_available=ds.size_available,
        data_notes=ds.notes, primary_horizon_min=P, headline_slippage=hs, fee_per_contract_side=ex["fee_per_contract_side"],
        sessions=dict(found=sorted(cov["session"]) if len(cov) else [], eligible=eligible, dev=dev, holdout=hold,
                      requested_span=[min(cov["session"]), max(cov["session"])] if len(cov) else None,
                      excluded=excl.to_dict("records")),
        counts=dict(decision_rows=int(len(sig)), crowded_rows=int(sig["crowded"].sum()), abstain_rows=int(sig["abstain"].sum()),
                    events_all=int(sig["event"].sum()),
                    events_tradeable=int((sig["event"] & sig["in_entry_window"] & sig["session_eligible"]).sum()),
                    events_outside_entry_window=int((sig["event"] & ~sig["in_entry_window"]).sum()),
                    events_in_excluded_sessions=int((sig["event"] & ~sig["session_eligible"]).sum()),
                    crowd_dir_equals_move_since_open=stats._num(np.mean(np.sign(E["close"] - E["sess_open"]) == E["direction"])) if len(E) else None),
        gates=g, arm_table=table, paired=paired, placebo=placebo, sensitivity=sens, forward_returns=fwd,
        heatmap_fwd=hm_fwd.to_dict("records"), heatmap_follow=hm_follow.to_dict("records") if len(hm_follow) else [],
        regimes=reg_rows, regime_by_session=regime, walkforward=wf, skip_reasons=skips.to_dict("records"),
        by_date=by_date.to_dict("records"),
        limits=[
            "Agreement between rule families is a proxy for shared simple rules, not proof that real traders or AI agents took those trades.",
            "Unlike the castle contest, the market has no known opponent pool or fixed payoff table; nothing here maps the contest result to SPY.",
            {"synthetic fixture": "Prices are SYNTHETIC (generated); this run demonstrates mechanics only.",
             "quote snapshot approximation": "Quotes are minute snapshots without verified NBBO status (Alpaca 'indicative' for the repo files); fills are an approximation.",
             }.get(ds.tier, f"Data tier: {ds.tier}."),
            "Volume/open interest, dealer gamma and GEX are not used; the optional LLM panel and volume-concentration signal were not built.",
        ])


def git_state():
    try:
        sha = subprocess.run(["git", "-C", C.ROOT, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        dirty = bool(subprocess.run(["git", "-C", C.ROOT, "status", "--porcelain", "--", "research/crowding", "configs"],
                                    capture_output=True, text=True).stdout.strip())
        return dict(commit=sha, crowding_code_dirty=dirty)
    except Exception:
        return dict(commit=None, crowding_code_dirty=None)


def _json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return None if np.isnan(o) else float(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, (pd.Timestamp, datetime)):
        return o.isoformat()
    if isinstance(o, float) and np.isnan(o):
        return None
    return str(o)


def clean(o):
    """Recursively turn NaN/inf/numpy scalars into JSON-safe values."""
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    return o


def write_run(cfg, ds, cov, sig, T, O, summary, run_dir, run_id, dev, hold, folds):
    data_hash = C.stable_hash(ds.inputs)
    run_id = run_id or f"{cfg['experiment']}-{data_hash[:8]}-{cfg['_hash'][:8]}"
    run_dir = C.resolve(run_dir or os.path.join("runs", "crowding", run_id))
    os.makedirs(run_dir, exist_ok=True)
    summary["run_id"] = run_id
    cov.to_csv(os.path.join(run_dir, "coverage.csv"), index=False)
    S = sig.copy()
    for c in ("ts", "decision_ts"):
        S[c] = S[c].astype("datetime64[ns, UTC]")
    try:
        S.to_parquet(os.path.join(run_dir, "signals.parquet"), index=False)
        sig_name = "signals.parquet"
    except ImportError:                                          # no pyarrow/fastparquet: documented fallback
        S.to_csv(os.path.join(run_dir, "signals.csv"), index=False)
        sig_name = "signals.csv"
    O.to_csv(os.path.join(run_dir, "orders_simulated.csv"), index=False)
    T.to_csv(os.path.join(run_dir, "trades.csv"), index=False)
    with open(os.path.join(run_dir, "summary.json"), "w") as f:
        json.dump(clean(summary), f, indent=1, default=_json_default, allow_nan=False)
    import importlib.metadata as md
    pk = {}
    for p in ("numpy", "pandas", "pyarrow", "PyYAML"):
        try:
            pk[p] = md.version(p)
        except md.PackageNotFoundError:
            pk[p] = None
    manifest = dict(
        run_id=run_id, created_at_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        command=" ".join(sys.argv), tier=ds.tier, labels=summary["labels"], size_available=ds.size_available,
        rules_version=cfg["rules_version"], config_path=cfg["_path"], config_sha256=cfg["_hash"], config=C.public(cfg),
        seeds=dict(bootstrap_and_placebo=cfg["evaluation"]["seed"]), data_sha256=data_hash, inputs=ds.inputs,
        raw_counts={k: v for k, v in ds.raw_counts.items() if k != "bar_stats"}, code=git_state(),
        python=platform.python_version(), packages=pk,
        splits=dict(dev=dev, holdout=hold, walkforward=[dict(fold=f["fold"], test=f["test"], purged=f["purged"]) for f in folds]),
        holdout_policy="Config was frozen before the first real-data run. Any rule change after viewing holdout results "
                       "turns this holdout into development data; record a new rules_version.",
        artifacts=dict(manifest="manifest.json", coverage="coverage.csv", signals=sig_name,
                       orders="orders_simulated.csv", trades="trades.csv", summary="summary.json", report="report.html"),
        scope="Research and local paper simulation only. No broker connection, no orders.")
    with open(os.path.join(run_dir, "manifest.json"), "w") as f:
        json.dump(clean(manifest), f, indent=1, default=_json_default, allow_nan=False)
    from . import report
    report.build(run_dir)
    return run_dir
