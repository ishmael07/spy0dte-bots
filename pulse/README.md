# Pulse · SPY 0DTE paper desk

[Interactive desk](https://ishmael07.github.io/spy0dte-bots/pulse.html) · [Daily records and stress runs](../docs/pulse-trades.csv) · [Input snapshot](https://github.com/ishmael07/spy0dte-bots/tree/7a23b902cbdfaa40ea08c8a4996e6c167a3630f4)

## Decision on December 17, 2026

Run Daily and Selective side by side on new data with separate $500 simulated balances. Daily targets an entry each session. Selective tests whether skipping weak setups is worth more than daily activity. Both lost on a fresh November 12 start. Neither supports a claim of consistent outperformance.

| Account or test | Entries | End | Return | Max drawdown |
|---|---:|---:|---:|---:|
| Daily, 2¢ | 48 | $1,212.25 | +142.5% | 31.7% |
| Daily, 5¢ | 48 | $1,017.25 | +103.5% | 38.3% |
| Selective, 2¢ | 39 | $1,786.95 | +257.4% | 20.1% |
| Selective, 5¢ | 39 | $1,084.95 | +117.0% | 35.7% |
| Daily, Nov 12 restart, 2¢ | 24 | $336.45 | −32.7% | 59.2% |
| Selective, Nov 12 restart, 2¢ | 21 | $357.35 | −28.5% | 56.7% |
| Daily, including backfilled marks, 2¢ | 48 | $1,702.60 | +240.5% | 28.4% |
| Daily, including backfilled marks, 5¢ | 25 | $80.50 | −83.9% | 83.9% |
| Fractional SPY shares | 1 | $448.39 | −10.3% | — |
| S&P 500 price index equivalent | — | $447.84 | −10.4% | — |

October 9 open to December 16 close, except the explicitly restarted books. SPY uses the first open and last available regular session bar in the archive. The [S&P price index](https://finance.yahoo.com/quote/%5EGSPC/history/) uses 7,786.36 to 6,974.08, or 7,550.84 for the restart. Both exclude dividends. Drawdown measures end-of-session equity, so intraday losses can exceed it. The reference accounts below have different fill assumptions.

Daily won 17 of 48. The $750 put on November 5 made $589.70 and the $750 call on November 9 made $340.70. Subtracting both from realized simulated P&L leaves **−$218.15**. This arithmetic holds the remaining tickets constant. Rerunning with different balances can change every later strike. Daily had $1,378.80 after 24 sessions and then lost $166.55. It peaked at $1,724.60 on November 17. December alone cost $205.95. The 2¢ Daily mean was +$14.84 per session. Its descriptive 95% interval was −$14.77 to +$53.35 (4,000 circular block resamples of length 48 with five-session blocks, seed 1216). It excludes model selection uncertainty.

Direction mattered. Daily puts made $725.90 while calls lost $13.65. The 37 confirmed trades made $705.55 and the 11 fallback trades made just $6.70. The difference between Daily and Selective is larger than $6.70 because waiting can produce a different entry and balances change the affordable strikes. For instance, on Oct 15 Daily lost $31.30 on a put. Waiting for confirmation produced a $111.70 call winner in Selective. On Oct 30 the two accounts chose different put strikes and earned −$3.30 and +$439.70 respectively. A small execution difference can dominate the signal.

## What failed across the bots

All 486 stored configuration totals reconcile to the trade rows in the Dec 16 site, including the short dry run. They reuse dates, rules and signals. The detailed session review covers the 334 trades of the 13 learning bots under the site's $500, 50%, unrestricted convention, the stored Apex simulation, and filled $500 Apex/Edge ledger rows. The Bot audit controls expose all saved settings. A dash denotes no result.

| Default replay | End | Wins / trades | What stood out |
|---|---:|---:|---|
| Sniper | $324.38 | 4/17 | Oct 16 made $739.88, more than the ending equity. |
| Sniper+ | $56.46 | 1/9 | The 50-day filter left nine trades. The sole win paid $5.94. |
| Sniper++ | $92.46 | 1/9 | Exit changes saved some cash but retained the same low hit rate. |
| Sniper+ scalp | $214.46 | 2/9 | The largest gain was $40.94. |
| Sniper++ scalp | $224.46 | 0/9 | Even the least bad result lost $5.06. |
| Sniper+++ | $44.94 | 6/24 | Multiple trades per day repeated directional bets. Nov 16 cost $125.12. |
| Sniper4 | $17.98 | 2/14 | Tiering and adding rarely reached the profitable part of the rule. |
| Time | $18.56 | 2/17 | Long holds helped Oct 16. Two wins could not pay for 15 losses. |
| Sniped1 | $29.48 | 7/35 | 35 one-minute entries on 15 days. The saved spec reports thousands of configurations tried. |
| CombinedBot | $10.96 | 4/27 | The sleeves overlapped. Shared cash magnified repeated losses. |
| Every day | $878.24 | 14/47 | Nov 13 earned $2,424.70. Nov 16 alone lost $784.48. Drawdown hit 88.4%. |
| Noise Area | $340.88 | 14/43 | Slow exits held the Oct 16 trend but Oct 21 cost $894.14. |
| Noise Area+ | $940.36 | 19/74 | Faster checks captured Oct 16. Reversals on Dec 14 cost $1,140.44. Drawdown hit 84.9%. |

The 127 STOP exits all lost money. Only eight of the 83 NOISE TRAIL exits won. In contrast, 15 of 18 trades lasting to the 3:45 exit won. This is a survival effect. Losing trades tend to hit stops first. Deleting stops does not follow from those counts. The most useful lesson is to keep the premium small enough to survive several failed breakouts without giving up exposure to a sustained move.

**Rank depends on the configuration.** Pulse Daily beat the 13 default balances. Noise Area+ at 25% ended at $2,333.04 and its 50% cash-rule run ended at $4,011. The stored Apex simulation ended at $2,998, with $2,020 from November 5. These are simulations. The $500 Apex aggressive, balanced and survival broker paper books ended at $384, $450 and $462 over the shorter period starting Nov 6. Aggressive trend rides lost $110, while three fades made $24. In Edge's eight-session sample, Buy placed no trades. XSP Range, Flow 1 pm and Flow 2 pm finished at $392, $269 and $241. All three lost on Dec 10 as the index sold off. A spread sold near the money can lose almost its width less credit on a persistent move.

**Fill audit.** The shared order log has 577 records across both balances. 443 were marked missed, 125 have closed P&L, nine lack a completed round trip. The runner rejects signals older than five minutes. Every day recorded +$1,550 over ten closed $500 paper orders and Noise Area+ −$412 over 19. These are partial order sums, not standalone compounded accounts. The diagnostic in Bot audit pairs the first two-sided observations 1–6 minutes after each reported entry and exit, one contract, matching strike, 2¢ adverse and $0.65 on each side. Noise Area+ showed +$234.20 on 60 matches, Every day −$466.90 on 36. It excludes unmatched positions, partial exits, adds and capital constraints. It tests fill sensitivity without claiming equal execution.

## News and timing

The desk links all 48 trading dates to sourced [market summaries](context.json). They are for attribution after the fact. They never feed the historical decision function. Association cannot establish what caused a quote change.

- [Oct 16](https://apnews.com/article/d2655f64db7ec8ae450525d58f97b628) saw broad technology weakness. Noise Area entered a put at 11:30 and made $2,231.76. Pulse lacked two-sided morning coverage and entered at 12:56.
- [Nov 5](https://apnews.com/article/afe254c608c3d1fe2ea792812ba9765a) saw the S&P fall 4.4% amid an AI infrastructure selloff. At 09:46 SPY was $756.60 versus VWAP $761.36. The first intent had exceeded its limit. The next strike filled at $0.85 at 09:47 and the trail exited at $6.76 at 11:19.
- [Nov 9](https://www.reuters.com/business/wall-st-futures-rise-after-rough-week-nvidia-unsettles-investors-2026-11-09/) brought a rebound as oil eased. Nov 13 had [premarket chip pressure](https://www.investopedia.com/5-things-to-know-stock-market-november-13-2026-12250347) before the profitable 09:49 put.
- [Nov 25](https://apnews.com/article/94fdb0ecb060ec65c0b02879ce0d2d09) reversed most of a 3.2% intraday drop. All 13 default tickets lost. Early direction alone did not describe the close.
- The [Dec 9 Fed statement](https://www.federalreserve.gov/newsevents/pressreleases/monetary20261209a.htm) came at 14:00, after Pulse's morning entry. Only the scheduled date was known. [Dec 10 CPI](https://www.bls.gov/news.release/archives/cpi_12102026.htm) came at 08:30. Pulse bought a call on an early bounce. Its 10:06 stop lacked a later two-sided bid for that strike, so the entire $67.65 was charged. [Dec 14](https://www.fidelity.com/news/article/us-markets/202612141045RTRSNEWSCOMBINED_L6N47P0T6_1) started with a tech rebound that faded. The 10:45 report came after Pulse's 10:01 exit.

## Which evidence transferred

The long archive contains 687 session summaries and 28 later Edge rows. It supports independent first-breakout and spread diagnostics, not a minute-by-minute reconstruction of Pulse. The research scripts refer to a local lab5/hist data store absent from this repository. The signal-candidate notes, individual-stock gaps, jumps, flow and news-shock code are hypotheses where no underlying results are committed. The separate [crowding branch](https://github.com/ishmael07/spy0dte-bots/tree/crowding-lab/research/crowding) treats simple-rule agreement as a proxy. Three variations of the same trend are weak evidence for three independent bets.

- The [intraday momentum paper](https://concretumgroup.com/wp-content/uploads/2026/02/Beat-the-Market.pdf) trades SPY shares. The site's 663 option conversions averaged −$1.32 at 2¢. In the independent first-breakout series the mean fell from −$2.33 to −$10.79 in the two earlier periods then jumped to +$93.29 over 32 recent trades. Cheap opening straddles helped historically. There is no basis to assume the recent unusually large moves recur.
- The [first-to-last-half-hour result](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2440866) did not carry into the priced option test. It lost $3.38 per trade in period two. All five broad directional tests lost at 2¢. Of 420 classic signal, structure and exit combinations, seven had positive 5¢ means in both earlier periods. One winning creator call worth $114 is insufficient evidence.
- [Intraday risk-premium research](https://www.paris-december.eu/sites/default/files/papers/2024/paper-rodrigo-hizmeri.pdf) motivates comparing implied and realized moves. The 14:00 rich-straddle butterfly earned $13.33 per trade at 2¢ in period two, only $1.33 at 5¢. The 13:00 SPY heavier-side premium sale fell from $12.22 to $5.45, QQQ from $15.66 to $3.00. Cash-settlement proxies cannot establish fills or handle SPY assignment. Pulse holds only long options.
- Of 18 Edge research proposals, 16 were rejected and two absolute-gap filters were on trial. Many trials and repeated inspection create [selection bias](https://academic.oup.com/jrssig/article/18/6/22/7038278). The research tab exposes 32 final rule variants at two costs. The first 24 days informed the 15-minute start. Coverage handling, risk and fallback alternatives were explored during development. The second period is a restart sensitivity check, not an untouched holdout.

## Reproduction and operation

Use Python 3.12 and the existing runner dependencies. From the project root on the Pulse release commit run the following commands.

```sh
python -m unittest pulse.test_pulse -v
python -m pulse.audit
python -m http.server 8000 --directory docs
```

The build deliberately checks the Dec 16 cutoff so future publishes cannot silently revise the study. To reproduce later, use a separate checkout of the original Pulse commit. The ongoing account lives in the existing runner and needs no change to the workflow or new secrets.

- The 48-session replay contains 18,423 regular-session SPY bars and 385,631 valid quote observations across 9,030 minute buckets. Oct 8 was a partial warm-up. 464,577 equal-price rows were excluded. The [Alpaca indicative feed](https://docs.alpaca.markets/us/docs/historical-option-data) modifies quotes. Raw exchange sizes and timestamps are missing. Archived IEX bars may include revisions. Existing paper.py can fill leading holes with the first future mid, carry stale marks or adjust a price within a bar. Pulse never forward-fills a quote.
- Each UTC snapshot key describes the minute just completed. Display times are its next ET boundary, rounded to the minute. Entry waits for a later snapshot, expires after six minutes and checks the original budget again. The spread must be at most 10¢ and 20% of the ask. At signal time the ask must be at least 12¢. The tape needs 85% coverage, relaxed to 65% after noon with the latest 15 minutes complete. A queued exit waits for a later bid. Gaps can exceed the intended loss. Early close on Nov 27 is included.
- The forward feed uses only fresh poll observations for the correct expiry, rejects vendor timestamps outside 0–120 seconds, and reads the session close from the broker clock. An outage can prevent a trade. On recovery it never invents missed entries. Desk state is saved atomically and persisted by the existing GitHub publishing cycle. A crash before a push can lose unpublished minutes. GitHub Pages and the live branch are delayed monitoring surfaces.
- The live risk filter reads the same-day Edge brief and recent timestamped headlines. A match or elevated morning risk halves the dollar cap. It does not forecast direction. A missing brief leaves the market rules and calendar active. The news overlay has no complete point-in-time archive and has no claimed backtested contribution. Without the Fed cap Daily ended at $1,165.25, a comparison spanning only two decisions.
- The desk shadows standard and reduced budgets at identical opening cash. It uses half the next budget only if the smaller allocation beats the standard allocation in each half of 20 paired resolved forward sessions, reverting when that comparison fails. The rule has no demonstrated benefit. The trial that automatically reduced risk after losing streaks finished at $175.60 under 5¢ costs. The desk never increases the cap, edits its code or submits orders. There is no persistent ChatGPT session behind it.
