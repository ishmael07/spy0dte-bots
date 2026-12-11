"""Crowd score + opportunity events.

score: average the signed votes inside each family (missing variants skipped; a family with no ready variant is
missing), then average across the families that are available. Fewer than `min_families` available -> abstain.
Missing is tracked separately from neutral (0). Each family has exactly one vote however many variants it has.

Event ("opportunity"): the crowd becomes crowded (|score| >= threshold, >= min_families available) in direction d
and either (a) no event has fired yet this session, (b) the last event was in the other direction, or (c) since the
last event |score| fell below `rearm_below` (re-armed). Abstaining does not re-arm. State resets each session.
"""
import numpy as np
import pandas as pd


def score(votes, families, min_families):
    out = votes[["session", "ts", "decision_ts", "k", "close", "vwap", "sess_open"]].copy()
    fam_cols = []
    for fam, variants in families.items():
        cols = [f"v_{v}" for v in variants]
        out[f"f_{fam}"] = votes[cols].mean(axis=1, skipna=True)        # NaN if every variant missing
        out[f"n_{fam}"] = votes[cols].notna().sum(axis=1)
        fam_cols.append(f"f_{fam}")
    for c in votes.columns:
        if c.startswith("v_"):
            out[c] = votes[c]
    F = out[fam_cols]
    n = F.notna().sum(axis=1)
    raw = F.mean(axis=1, skipna=True)
    ok = n >= min_families
    out["n_families"] = len(fam_cols)
    out["n_available"] = n
    out["n_missing"] = len(fam_cols) - n
    out["participation"] = n / len(fam_cols)
    out["abstain"] = ~ok
    out["score"] = raw.where(ok)
    out["abs_score"] = out["score"].abs()
    out["direction"] = np.sign(out["score"]).fillna(0).astype(int)
    sgn = np.sign(F.to_numpy())
    d = out["direction"].to_numpy()[:, None]
    opp = np.nansum((sgn * d) < 0, axis=1)
    out["disagreement"] = np.where(ok & (out["direction"] != 0), opp / n.where(n > 0, 1), np.nan)
    out["n_up"] = np.nansum(sgn > 0, axis=1)
    out["n_down"] = np.nansum(sgn < 0, axis=1)
    out["n_neutral"] = np.nansum(sgn == 0, axis=1)
    return out


def events(sc, threshold, rearm_below, entry_ok=None):
    """Mark crowd events. entry_ok: optional bool array (inside the entry window); events outside it are kept but
    flagged so they are logged, never traded."""
    crowded = (sc["abs_score"] >= threshold) & (sc["direction"] != 0) & ~sc["abstain"]
    ev = np.zeros(len(sc), bool)
    sess, absd, dirs, cr = sc["session"].to_numpy(), sc["abs_score"].to_numpy(), sc["direction"].to_numpy(), crowded.to_numpy()
    last_dir, armed, cur = 0, True, None
    for i in range(len(sc)):
        if sess[i] != cur:
            cur, last_dir, armed = sess[i], 0, True
        if cr[i]:
            if last_dir == 0 or dirs[i] != last_dir or armed:
                ev[i] = True
                last_dir, armed = dirs[i], False
        elif not np.isnan(absd[i]) and absd[i] < rearm_below:
            armed = True
    out = sc.copy()
    out["crowded"] = crowded
    out["event"] = ev
    out["in_entry_window"] = True if entry_ok is None else entry_ok
    return out


def entry_window(sc, cal, cfg):
    """True where a new position may be opened: decision time <= hard exit - cutoff."""
    s = cfg["session"]
    lim = {}
    for d in sc["session"].unique():
        _, c = cal.open_close(d)
        lim[d] = c - pd.Timedelta(minutes=s["exit_buffer_min"] + s["entry_cutoff_min_before_hard_exit"])
    return (sc["decision_ts"] <= sc["session"].map(lim)).to_numpy()
