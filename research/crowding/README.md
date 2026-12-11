# SPY 0DTE Crowding Lab (research only)

**Question:** when several simple, independent rule families point at the same SPY move, does buying in that
direction (*follow*), against it (*fade*), or doing nothing (*no-trade*) work better after real spreads and fees?

**Scope:** research and local paper simulation only. Nothing here talks to a broker, places orders, runs on a
schedule, or changes the existing bots, configs, workflows, `docs/` (GitHub Pages) or homepage.

Limits that apply to every result:

- Agreement between rule families is a proxy for *shared simple rules*. It is not evidence that real traders or AI
  agents took those trades.
- The idea comes from a reel about a castle-allocation contest. Unlike that contest, the market has no known opponent
  pool and no fixed payoff table. The reel's reported win is not independently verified, and nothing here maps it to SPY.
- The repo's quotes are Alpaca **indicative** minute snapshots. They are not NBBO and carry no sizes or quote
  timestamps, so every run on them is labeled *quote snapshot approximation · size unavailable · exploratory*.

## Commands (run from the repo root)

```sh
pip install numpy pandas pyarrow pyyaml pytest        # Python 3.12+; pandas 2 or 3
python -m research.crowding doctor   --config configs/crowding.yml        # source, dates, coverage, gaps, gate pre-check
python -m research.crowding backtest --config configs/crowding.yml        # writes runs/crowding/<run-id>/
python -m research.crowding report   --run-dir runs/crowding/<run-id>     # rebuild report.html from the run files
python -m research.crowding demo                                          # no-key SYNTHETIC fixture, end to end
python -m pytest tests/crowding -q                                        # offline; sockets are blocked in tests
```

To view a report, open `runs/crowding/<run-id>/report.html` in a browser. It is a single file with no CDN or network
calls. `runs/` is git-ignored because it holds vendor-derived quotes. Don't copy reports into `docs/`.

## Run artifacts

| file | contents |
|---|---|
| `manifest.json` | run id, config text + sha256, rules version, seeds, input files + sha256, git commit, package versions, splits |
| `coverage.csv` | per session: calendar status, bars vs expected, quote counts by exclusion reason, near-ATM 5-min coverage overall and by ET hour, longest gap, cutoffs, usable flag + reason |
| `signals.parquet` | every decision minute: each variant vote, family scores, available/missing counts, score, abs score, direction, participation, disagreement, crowded/event flags, signed SPY forward returns (falls back to `signals.csv` if pyarrow is missing) |
| `orders_simulated.csv` | every simulated buy/sell attempt: eligible time, quote observation time, bid/ask, price rule, filled/missed + reason |
| `trades.csv` | one row per arm × horizon × event: status (`closed`/`unresolved`/`skipped`), reason, contract, all timestamps, bid/ask, fees, net $ at each slippage (`net_s0`, `net_s2`, `net_s5`), `common` flag |
| `summary.json` | verdict + gates, the arm table (scope × window × sample × slippage × horizon), bootstrap CIs, paired diffs, placebo distribution, cost and best-day sensitivity, forward returns, heatmaps, regimes, walk-forward, skip reasons |
| `report.html` | the self-contained local dashboard |

## What is simulated (rules v1, frozen in `configs/crowding.yml`)

**Crowd.** There are four families with one vote each. Variants inside a family are averaged, so a duplicated
parameter variant cannot manufacture consensus. Missing votes are tracked separately from neutral ones. With fewer
than 3 families available, the crowd abstains.

| family | variants | source |
|---|---|---|
| orb | `orb15_state`, `orb30_state`: 1m close above/below the first 15/30-minute range | same entry condition as `research/signals.py` orb15, as a per-minute state |
| ema_vwap | `ema9_vwap_3m_new`: 3m close > EMA9 > session VWAP (OHLC4 × IEX volume), mirrored for down | **new**: the repo has no 3-minute EMA9/OHLC4-VWAP or 10-minute rule, so this is not "the old one" |
| trend | `repo_supertrend_5m`, `repo_supertrend_15m` | the repo's own `signals.py` Supertrend (ATR 10, ×3), loaded unchanged through an adapter |
| meanrev | `vwap_z2_fade_1m` (fade a 2-sd VWAP deviation after 30 bars), `rsi14_5m_revert` (repo RSI, 70/30) | like `research/signals.py` vwap_fade; repo `rsi()` |

The score is the average across available families of each family's average vote. The crowd counts as "crowded"
when |score| ≥ 0.75 with at least 3 families available. An **event** fires when the crowd becomes crowded, flips
direction, or crosses back over 0.75 after re-arming. Re-arming means |score| fell below 0.50 since the last event.
State resets each session.

A structural note: the mean-reversion family usually leans against the other three. So the score essentially never
exceeds 0.75. "Crowded" therefore means "orb, ema_vwap and trend all agree, and meanrev is neutral". At every event
the crowd's direction equalled the sign of the move since the open (`counts.crowd_dir_equals_move_since_open`).

**Timing.** Votes use only completed bars. A bar is visible at its end time, or at its observation time if that is
later. A k-minute bar is visible only once it is complete. Orders become eligible 60 s after the signal. The fill is
the first valid quote observed *after* the signal and at or after that order time, within 180 s. A quote at the
signal's own timestamp is never used.

**Contract and fills.** Each trade is one long call (up) or put (down). The contract is same-day expiry, with the
strike nearest the last SPY close among contracts quoted in the 5 min before the signal. Ties go to the lower strike.
If that contract can't be filled, the trade is skipped with a reason; the code never switches strikes or uses
tomorrow's expiry. The buy is at the ask and the sale at the bid. Fees are $0.65 per contract per side, and an extra
adverse slippage grid of $0 / $0.02 / $0.05 per share applies to each side. The headline cost is $0.02.

Entry rules: ask ≥ $0.05, and spread ≤ max($0.15, 35% of mid). Mid prices are never used for P&L.

Example: one contract bought at $1.20 and sold at $1.45, with no extra slippage, nets (1.45 − 1.20) × 100 − 2 × 0.65 = **$23.70**.

**Exits.** The primary exit is a time exit after 15 minutes. 5 and 30 minutes are secondary horizons, and none was
picked after looking. The hard exit is 10 minutes before the actual close, which is 12:50 ET on half-days. No new
signals are taken in the last 20 minutes before the hard exit.

If no exit quote appears within 180 s of the due time, the trade is **unresolved**. It stays in every denominator at a
conservative bound: exit at $0 with both fees. The next quote seen afterwards is logged as a "late mark" but is not
used for P&L. One position is open at a time per arm.

**Arms.**

- `follow` and `fade` trade the same crowd events at 5, 15 and 30 minutes.
- `no_trade` is the benchmark at $0.
- `trend_only` is an independent baseline: every 30 min from 10:00 ET, it trades the direction of the session move
  if that move is at least 0.10%.
- 20 seeded `placebo` reps each pick a random minute in the same 30-minute ET slot of the same session as a real
  event, with a random direction.
- `base:<variant>` trades each rule alone, entering when its vote turns ±1 within a session.
- `base+crowd:<variant>` trades the same entries, but only when the crowd agrees.

The "common" sample keeps only events where follow *and* fade both filled. Results are reported for both the full
and common samples, so missing quotes on one side can't quietly favor the other.

**Evaluation.** Sessions are split chronologically. The last 20% of eligible sessions is an untouched holdout; the
rest is development, shown in 6-session walk-forward blocks with a 1-session purge. No parameters are fitted, so the
blocks show stability only. Threshold sensitivity is computed on development sessions only and was not used to
choose anything.

95% CIs come from a session-cluster bootstrap with 2,000 reps and a fixed seed. P&L is reported by date, by ET window
(9:30–12:00 vs 12:00–close) and by ex-post day regime, along with cost sensitivity and the result with the best day
removed.

**Evidence gates** (first pass, never a go-live signal): at least 30 usable quote sessions; at least 15 holdout
sessions; at least 50 matched filled holdout events; verified quote replay with visible sizes; and a 95% CI for
expectancy above $0 at the headline cost. Otherwise the verdict is *insufficient data*, *inconclusive* or *no robust
edge found*.

## Data tiers and inputs

Every run is stamped with one tier: `verified quote replay`, `quote snapshot approximation`,
`trade-only exploratory` or `synthetic fixture`. Indicative quotes can never be NBBO: a `files` run that declares
`verified quote replay` is downgraded automatically if the feed is indicative or quote timestamps are missing.

**`repo_live_json`** (default) reads the files that `alpaca/feed.py` writes to `alpaca/runtime/data/live/`:

- `spy_1m_D.json` holds IEX 1-minute bars. A bar is visible at its start time + 60 s.
- `quotes_D.json` maps `{"C775": {"HH:MM": [bid, ask]}}`, keyed by the UTC minute *before* the poll.
  - The real observation time is in [key + 60 s, key + 120 s). The lab uses key + 120 s, so no fill uses a quote
    before it existed.
  - `bid == ask` rows are back-filled option trade closes from `backfill_quotes()`. They are excluded as
    `locked_or_trade_print`; a genuinely locked market cannot be told apart in this format.
  - Snapshots carry no sizes and no vendor timestamp, so staleness cannot be checked.

**`files`**: bring your own data with `data.source: files`, `bars_path`, `quotes_path` (CSV or Parquet) and `tier`:

- bars: `ts` (bar start, UTC), `open`, `high`, `low`, `close`, `volume`; optional `obs_ts`, `session`, `vendor`, `feed`
- quotes: `obs_ts` (UTC time you could see it), `expiry` (YYYY-MM-DD), `strike`, `right` (C/P), `bid`, `ask`;
  optional `quote_ts` (vendor time; enables the stale check, >120 s), `bid_size`, `ask_size`, `multiplier`,
  `option_id`, `session`, `vendor`, `feed`, `ts_convention`

Quote exclusions are `no_ask`, `invalid_bid`, `crossed`, `locked_or_trade_print` (when configured),
`not_same_day_expiry`, `stale`, `quote_after_observation`, `outside_session` and `duplicate`. A session is usable when
at least 95% of its underlying bars are present and at least 50% of its 5-minute buckets have a valid call *and* put
quote within $1.50 of spot.

**Calendar.** There is a built-in NYSE table of holidays and 1 pm closes for 2024–2026, checked against
`exchange_calendars` XNYS. Other years raise an error unless `calendar_overrides` are given.

## Not built (by design or for lack of data)

- **Option volume-concentration signal:** the recorded quote files hold no option volume or prints classification.
- **GEX / dealer gamma:** no point-in-time documented data.
- **Offline LLM panel:** phase 2. It needs your permission for paid API use and would be labeled exploratory.
- **Re-simulating the existing repo bots** (Sniper, Noise Area, …) under these fills: their engines use mid prices
  plus a flat slippage and are not adapted here. The `base:*` arms are this lab's own rule versions.

Vendor upgrade paths: Alpaca historical options (OPRA feed) and Cboe Option Quote Intervals. Their documentation
hosts were unreachable from the build environment, so endpoints, depth and entitlements are **unconfirmed**. Nothing
was purchased or signed up for.

## Change log after the first real-data run (2026-12-11)

Rules v1 (`configs/crowding.yml`) were committed before the first real backtest (`d338bd3`). Afterwards:

1. **Bug fix in `base:*` entry triggers.** The first minute of each session counted as a new entry for
   continuous-state rules, because the previous row was missing. Those pseudo-entries could never fill: no quotes
   exist at 9:31, so all were skipped. The fix changes event counts for the base arms only.
2. **Report presentation fixes** (layout, notes). They change no computation.

The crowd, follow/fade, trend-only, placebo, cost and exit rules were not changed after seeing results.
