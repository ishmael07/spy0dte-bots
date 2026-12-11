"""Metrics, session-cluster bootstrap, chronological splits, evidence gates."""
import math

import numpy as np
import pandas as pd


def _num(x):
    return None if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))) else round(float(x), 4)


def metrics(t, col):
    """t: trade rows of one arm (all statuses). Filled = closed + unresolved (unresolved at conservative bound)."""
    f = t[t["status"].isin(["closed", "unresolved"])].sort_values("signal_ts")
    x = f[col].to_numpy(float)
    wins, losses = x[x > 0], x[x <= 0]
    eq = np.cumsum(x)
    dd = float((np.maximum.accumulate(np.concatenate([[0.0], eq])) - np.concatenate([[0.0], eq])).max()) if len(x) else 0.0
    gl = -losses.sum()
    return dict(events=int(len(t)), filled=int(len(f)), skipped=int((t["status"] == "skipped").sum()),
                unresolved=int((t["status"] == "unresolved").sum()), total=_num(x.sum()) if len(x) else 0.0,
                exp_per_trade=_num(x.mean()) if len(x) else None,
                net_per_event=_num(x.sum() / len(t)) if len(t) else None,
                win_rate=_num(len(wins) / len(x)) if len(x) else None,
                avg_win=_num(wins.mean()) if len(wins) else None, avg_loss=_num(losses.mean()) if len(losses) else None,
                profit_factor=_num(wins.sum() / gl) if gl > 0 else None, max_drawdown=_num(dd),
                sessions=int(f["session"].nunique()))


def cluster_boot_mean(t, col, reps, seed):
    """Session-cluster bootstrap of per-trade expectancy (ratio of sums over resampled sessions)."""
    f = t[t["status"].isin(["closed", "unresolved"])]
    if f.empty or f["session"].nunique() < 2:
        return None
    g = f.groupby("session")[col].agg(["sum", "count"])
    s, n = g["sum"].to_numpy(), g["count"].to_numpy()
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(g), size=(reps, len(g)))
    est = s[idx].sum(1) / np.maximum(n[idx].sum(1), 1)
    return dict(lo=_num(np.percentile(est, 2.5)), hi=_num(np.percentile(est, 97.5)), n_sessions=int(len(g)))


def paired_session_diff(a, b, col, reps, seed, sessions):
    """Per-session total(a) - total(b) over the given sessions (sessions with no trade count as 0)."""
    if len(sessions) < 2:
        return None
    fa = a[a["status"].isin(["closed", "unresolved"])].groupby("session")[col].sum()
    fb = b[b["status"].isin(["closed", "unresolved"])].groupby("session")[col].sum() if b is not None else pd.Series(dtype=float)
    d = (fa.reindex(sessions, fill_value=0.0) - fb.reindex(sessions, fill_value=0.0)).to_numpy(float)
    rng = np.random.default_rng(seed)
    est = d[rng.integers(0, len(d), size=(reps, len(d)))].mean(1)
    return dict(mean=_num(d.mean()), lo=_num(np.percentile(est, 2.5)), hi=_num(np.percentile(est, 97.5)),
                n_sessions=int(len(d)))


def exclude_best_day(t, col):
    f = t[t["status"].isin(["closed", "unresolved"])]
    if f["session"].nunique() < 2:
        return None
    tot = f.groupby("session")[col].sum()
    g = f[f["session"] != tot.idxmax()][col]
    return dict(best_day=tot.idxmax(), best_day_total=_num(tot.max()), exp_per_trade=_num(g.mean()), filled=int(len(g)))


def split(sessions, holdout_fraction, wf_size, purge):
    s = sorted(sessions)
    n_hold = max(1, int(math.ceil(len(s) * holdout_fraction))) if len(s) >= 2 else 0
    dev, hold = s[:len(s) - n_hold], s[len(s) - n_hold:]
    folds = []
    start = wf_size
    while start < len(dev):
        test = dev[start:start + wf_size]
        train = dev[:max(0, start - purge)]
        folds.append(dict(fold=len(folds) + 1, train=train, purged=dev[max(0, start - purge):start], test=test))
        start += wf_size
    return dev, hold, folds


def gates(g, n_quote_sessions, n_eval_sessions, matched, tier, size_available, primary):
    """primary: dict arm -> {'exp': .., 'ci': {lo, hi}} at realistic cost on the evaluation block."""
    checks = [
        dict(name="usable quote sessions", need=g["min_quote_sessions"], have=n_quote_sessions,
             ok=n_quote_sessions >= g["min_quote_sessions"]),
        dict(name=f"independent evaluation sessions ({g.get('eval_scope', 'holdout')})", need=g["min_eval_sessions"],
             have=n_eval_sessions, ok=n_eval_sessions >= g["min_eval_sessions"]),
        dict(name="matched filled events (follow & fade both filled) in evaluation", need=g["min_matched_filled_events"],
             have=matched, ok=matched >= g["min_matched_filled_events"]),
        dict(name="data tier is verified quote replay", need="verified quote replay", have=tier,
             ok=tier == "verified quote replay"),
        dict(name="visible quote size for 1-lot fills", need="sizes present", have="present" if size_available else "unavailable",
             ok=bool(size_available)),
    ]
    data_ok = all(c["ok"] for c in checks[:3])
    edge = {}
    for arm, p in primary.items():
        ci = p.get("ci")
        edge[arm] = "positive (CI > 0)" if ci and ci["lo"] is not None and ci["lo"] > 0 else \
            "negative (CI < 0)" if ci and ci["hi"] is not None and ci["hi"] < 0 else \
            "CI crosses zero" if ci else "no CI (too few sessions/trades)"
    any_pos = any(v.startswith("positive") for v in edge.values())
    if tier == "synthetic fixture":
        verdict = "SYNTHETIC FIXTURE — mechanics demo only, no market conclusion possible"
    elif not data_ok:
        verdict = "INSUFFICIENT DATA — inconclusive" + ("" if any_pos else "; no robust edge found in what was tested")
    elif not any_pos:
        verdict = "NO ROBUST EDGE FOUND"
    elif not all(c["ok"] for c in checks):
        verdict = "EXPLORATORY ONLY — point estimate positive but data tier/size do not qualify as evidence"
    else:
        verdict = "PASSES FIRST-PASS RESEARCH GATES — research only; next step is forward timestamped logging, not live trading"
    return dict(checks=checks, edge=edge, verdict=verdict)
