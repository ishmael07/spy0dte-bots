"""python -m research.crowding {doctor,backtest,report,demo} ...  (run from the repo root)"""
import argparse
import os
import sys

from . import backtest, config, data, report


def doctor(cfg):
    ds = data.load(cfg)
    cov = backtest.coverage(ds, cfg)
    print(f"source        : {cfg['data']['source']}  (vendor {cfg['data'].get('vendor')}, option feed {cfg['data'].get('option_feed')}, "
          f"underlying feed {cfg['data'].get('underlying_feed')})")
    print(f"tier          : {ds.tier}")
    print(f"quote sizes   : {'present' if ds.size_available else 'NOT AVAILABLE -> any result is exploratory'}")
    for n in ds.notes:
        print(f"note          : {n}")
    print(f"inputs        : {len(ds.inputs)} files, raw bar rows {ds.raw_counts['bar_rows']}, raw quote rows {ds.raw_counts['quote_rows']}")
    print(f"quote quality : " + ", ".join(f"{k}={v}" for k, v in sorted(ds.raw_counts['quote_quality'].items())))
    if not len(cov):
        print("NO DATA FOUND"); return 2
    print(f"date range    : {cov['session'].min()} -> {cov['session'].max()}  ({len(cov)} dates with files)")
    usable = cov[cov["usable"].fillna(False).astype(bool)]
    print(f"usable        : {len(usable)} sessions" + (f"  ({usable['session'].min()} -> {usable['session'].max()})" if len(usable) else ""))
    print("\nper session (bar coverage | near-ATM 5-min quote coverage | longest quote gap | first/last ok quote ET):")
    for r in cov.itertuples():
        flag = "OK " if r.usable else "-- "
        bc = getattr(r, "bar_coverage", float("nan"))
        print(f"  {flag}{r.session} {str(r.calendar):12s} bars {bc if bc == bc else 0:5.0%} | quotes {getattr(r, 'quote_coverage', 0) or 0:5.0%} | "
              f"gap {getattr(r, 'longest_quote_gap_min', 0) or 0:4.0f}m | {getattr(r, 'first_ok_quote_et', '') or '':5s}-{getattr(r, 'last_ok_quote_et', '') or '':5s} {r.reason or ''}")
    hours = [c for c in cov.columns if c.startswith("cov_")]
    if len(usable):
        print("\nmean near-ATM coverage by ET hour (usable sessions): " +
              "  ".join(f"{c[4:6]}h {usable[c].mean():.0%}" for c in hours if usable[c].notna().any()))
    g = cfg["evaluation"]["gates"]
    n_hold = max(1, -(-len(usable) * cfg["evaluation"]["holdout_fraction"] // 1)) if len(usable) else 0
    print(f"\ngate pre-check: usable sessions {len(usable)} (need {g['min_quote_sessions']}), "
          f"holdout sessions ~{int(n_hold)} (need {g['min_eval_sessions']}), tier '{ds.tier}' (need 'verified quote replay'), "
          f"sizes {'present' if ds.size_available else 'missing'}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m research.crowding")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("doctor", "backtest"):
        p = sub.add_parser(name)
        p.add_argument("--config", default="configs/crowding.yml")
        if name == "backtest":
            p.add_argument("--run-dir")
            p.add_argument("--run-id")
            p.add_argument("--no-sensitivity", action="store_true")
    p = sub.add_parser("report"); p.add_argument("--run-dir", required=True)
    p = sub.add_parser("demo", help="no-key synthetic fixture run, end to end (watermarked report)")
    p.add_argument("--run-dir", default="runs/crowding/fixture-demo")
    a = ap.parse_args(argv)
    if a.cmd == "doctor":
        return doctor(config.load(a.config))
    if a.cmd == "backtest":
        out = backtest.run(config.load(a.config), a.run_dir, a.run_id, sensitivity=not a.no_sensitivity)
        print(f"run folder: {out}\nreport    : {os.path.join(out, 'report.html')}")
        return 0
    if a.cmd == "report":
        print(report.build(config.resolve(a.run_dir)))
        return 0
    if a.cmd == "demo":
        out = backtest.run(config.load(config.resolve("configs/crowding_fixture.yml")), a.run_dir, "fixture-demo")
        print(f"SYNTHETIC FIXTURE demo -> {os.path.join(out, 'report.html')}")
        return 0


if __name__ == "__main__":
    sys.exit(main())
