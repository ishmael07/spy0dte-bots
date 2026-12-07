"""Edge — the rules, in one place. The live engine, the simulation and the 677-day backtest all import this file,
so a number changed here changes all three.

Two separate $500 accounts, one play each, at most one trade a day per account:

  BUY    (account "buy")   buy an at-the-money SPY call or put on the first breakout of the day's normal range
         (apex.core ride rule), only on days when the 9:33 straddle is cheap (implied move < 0.45% of SPY). Out when
         SPY closes back inside the range, or at 15:40. Most it can lose: what it paid.
  RANGE  (account "range") at 14:00 sell an XSP iron fly (sell the at-the-money call and put, buy the call and put
         WIDTH points away) and hold it to the cash settlement at the bell. Most it can lose: WIDTH x 100 - credit,
         set aside up front. Skipped on Fed-decision days and when the 9:33 straddle is very expensive (>= 0.80%).

  FLOW   (account "flow")  at 13:00 look at which side of the SPY 0DTE chain has had more premium traded since the open
         (calls or puts) and SELL that side: an at-the-money XSP call or put credit spread, FLOW_WIDTHS wide, held to
         the cash settlement. Most it can lose: width x 100 - credit. Evidence: cp/flow.py, cp/sell_flow.py, cp/flow_lag.py
         (buying the heavier side was the most reliable loser in the lab; this is the other side of that trade).

Size follows the balance: one contract per LOT_CAPITAL dollars in the account (so a second contract at 2x, a third
at 3x ...), never less than one while one still fits, and the pre-market AI brief can only cut it (never add).
Why $600 a contract: on 677 days one contract of either play had a worst losing run of $500-1,100, and the
variance/mean ("Kelly") capital per contract was $430-720 for the range play. $500 is therefore a full-size bet:
the account can be wiped out (never more than that). lab5/edge_bt.py shows what that looked like in each period.
Evidence and caveats: lab5/atlas*.py, lab5/edge_bt.py, reports/SPY 0DTE winning strategy research.md.
"""
START_CASH = 500.0
START_DAY = "2026-12-07"

LOT_CAPITAL = 600.0    # dollars of balance per contract
MAX_LOTS = 20          # ceiling on contracts per trade (keeps the backtest inside what XSP could fill)
MAX_F = 0.50           # one contract may never cost / risk more than this share of the balance
RIDE_DIAL_MAX = 0.45   # ride only when the 9:33 implied move is below this (% of SPY)
RANGE_DIAL_MAX = 0.80  # range skipped at or above this
RANGE_BAR = 270        # 14:00 ET (minute index, 0 = 9:30)
RIDE_END = 371         # Session end -> ride is flat on the 15:40 bar (Alpaca starts closing expiring SPY options ~15:45)
WIDTHS = (3, 2)        # iron-fly wing distance, widest that fits first
MIN_CREDIT_SHARE = 0.25  # don't sell a fly that pays less than this share of its width (stale / crossed quotes)

# Fed decision days (statement 14:00 ET): no range trade.
FOMC = {"2024-01-31", "2024-03-20", "2024-05-01", "2024-06-12", "2024-07-31", "2024-09-18", "2024-11-07", "2024-12-18",
        "2025-01-29", "2025-03-19", "2025-05-07", "2025-06-18", "2025-07-30", "2025-09-17", "2025-10-29", "2025-12-10",
        "2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17", "2026-07-29", "2026-09-16", "2026-10-28", "2026-12-09",
        "2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09", "2027-07-28", "2027-09-15", "2027-10-27", "2027-12-08"}

FLOW_BAR = 210         # 13:00 ET
FLOW_LATE = 15         # minutes after 13:00 the flow trade may still open
FLOW_DATA_LAG = 15     # minutes: the flow is read through 12:45 (Alpaca's free option bars are 15 min delayed)
FLOW_SLOTS = {"flow": FLOW_BAR, "flow2": 270}   # account -> entry bar. flow2 = the same rule at 14:00 (cp/flow_improve.py: the one
                                               # other entry time that beat 13:00 in both the design and the test period)
FLOW_WIDTHS = (3, 2)   # credit-spread width, widest that fits first
FLOW_MIN_SHARE = 0.20  # don't sell a spread that pays less than this share of its width
FLOW_MIN_PREMIUM = 5e6 # dollars of option premium that must have traded for the reading to count


def flow_side(imb):
    """imb = (call premium - put premium) / total since the open. Sell the heavier side."""
    return "C" if imb > 0 else "P"


AI_MULT = {"normal": 1.0, "reduce": 0.5, "skip": 0.0}


def ride_ok(imp_pct):
    return imp_pct is not None and imp_pct == imp_pct and imp_pct < RIDE_DIAL_MAX


RICH_MIN = 1.09        # range trade only when the 14:00 straddle prices at least this multiple of the forecast move
RANGE_LATE = 15        # minutes after 14:00 the range trade may still open (a cloud job hand-off can land on 14:00)
RICH_DAYS = 60         # sessions behind the forecast


def move_forecast(history, closes_today):
    """Expected |move from 14:00 to the close| as a fraction of price.
    history: per earlier session, the list of 1-minute closes on the 390-minute grid (None = no print);
    closes_today: today's closes for minutes 0..RANGE_BAR. Forecast = mean(past move / past morning vol) x today's morning vol."""
    import math

    def vol(c):
        c = [x for x in c[:RANGE_BAR + 1] if x]
        return math.sqrt(sum(math.log(b / a) ** 2 for a, b in zip(c, c[1:]))) if len(c) > 100 else None

    ratios = []
    for c in history[-RICH_DAYS:]:
        tail = [x for x in c[385:] if x]
        at = next((x for x in reversed(c[:RANGE_BAR + 1]) if x), None)
        v = vol(c)
        if tail and at and v:
            ratios.append(abs(tail[-1] / at - 1) / v)
    v = vol(closes_today)
    return sum(ratios) / len(ratios) * v if len(ratios) >= 20 and v else None


def rich_ok(rich):
    return rich is not None and rich == rich and rich >= RICH_MIN


def range_ok(day, imp_pct):
    return day not in FOMC and imp_pct is not None and imp_pct == imp_pct and imp_pct < RANGE_DIAL_MAX


def qty_for(equity, worst_per_contract, ai="normal"):
    """contracts for a trade whose worst case is worst_per_contract dollars each; 0 = don't trade"""
    m = AI_MULT.get(ai, 1.0)
    if m == 0 or worst_per_contract <= 0 or worst_per_contract > MAX_F * equity:
        return 0
    return min(MAX_LOTS, max(1, int(m * equity // LOT_CAPITAL)))


def ride_pick(equity, asks, ai="normal"):
    """asks: [(strike, ask), ...] ordered at-the-money first, then one and two strikes out. -> (strike, ask, qty) or None"""
    for k, ask in asks[:3]:
        q = qty_for(equity, ask * 100, ai)
        if q:
            return k, ask, q
    return None


def range_pick(equity, credits, ai="normal"):
    """credits: {width: net credit per share}. -> (width, credit, qty) or None"""
    for w in WIDTHS:
        cr = credits.get(w)
        if cr is None or cr != cr or cr < MIN_CREDIT_SHARE * w or cr >= w:
            continue
        q = qty_for(equity, (w - cr) * 100, ai)
        if q:
            return w, cr, q
    return None


def flow_pick(equity, credits, ai="normal"):
    """credits: {width: net credit per share}. -> (width, credit, qty) or None"""
    for w in FLOW_WIDTHS:
        cr = credits.get(w)
        if cr is None or cr != cr or cr < FLOW_MIN_SHARE * w or cr >= w:
            continue
        q = qty_for(equity, (w - cr) * 100, ai)
        if q:
            return w, cr, q
    return None


def hhmm(bar):
    """minute index since 9:30 -> 'HH:MM'"""
    return f"{(570 + bar) // 60}:{(570 + bar) % 60:02d}"
