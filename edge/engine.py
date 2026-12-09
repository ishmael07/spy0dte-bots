"""Edge live engine: three $500 paper accounts, one play each (edge/rules.py), decisions the instant a bar closes.

  buy    SPY 0DTE call/put on the day's first range breakout, cheap-straddle days only          (single-leg orders)
  range  XSP 0DTE iron fly sold at 14:00 and held to the cash settlement at the bell           (one 4-leg order)
  flow   XSP 0DTE call or put credit spread sold at 13:00 on the side with the heavier premium flow, held to the bell (one 2-leg order)

It reuses Apex's plumbing (apex/stream.py: websocket streams, bar replay after a restart, quote cache) and Apex's
parity-tested ride rule (apex/core.py). Everything it does is written twice in each trade record:
  real  what the Alpaca paper account actually filled
  sim   the same trade at the mid price it saw at decision time, minus a fixed cost (SIM_SLIP per leg)
so the page can show both and the gap between them. A signal that fires while the engine is offline is logged as
"missed" with no fill on either side — the page counts those too.

  python3 edge/engine.py --env ~/dawn-raid/.env [--max-minutes 340] [--dry]
"""
import argparse
import asyncio
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from alpaca import feed, orders  # noqa: E402
from apex import core  # noqa: E402
from apex.stream import Apex, DATA, ET, LIVE, minute_index, now_et  # noqa: E402
from edge import rules, wire  # noqa: E402
from edge.ai import Research  # noqa: E402

SIM_SLIP = 0.02               # simulation: cents per leg per side away from the mid (the backtest's assumption)
FLY_STEPS = (0.03, 0.06, 0.10)  # real order: give up this much of the mid credit, one step every FLY_WAIT seconds
FLY_WAIT = 25
ACCTS = ("buy", "range", "flow", "flow2")


def xsp(day, side, strike):
    return f"XSP{day[2:4]}{day[5:7]}{day[8:10]}{side}{int(round(strike * 1000)):08d}"


def official_closes():
    """{day: S&P 500 official close / 10} — what XSP options settle to. Yahoo (same evening), then FRED (next day)."""
    out = {}
    try:
        r = requests.get("https://fred.stlouisfed.org/graph/fredgraph.csv", params=dict(id="SP500", cosd=(now_et() - timedelta(days=40)).strftime("%Y-%m-%d")), timeout=15)
        for line in r.text.strip().splitlines()[1:]:
            d, v = line.split(",")[:2]
            if v not in ("", "."):
                out[d] = float(v) / 10
    except (requests.RequestException, ValueError):
        pass
    try:
        r = requests.get("https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPC", params=dict(range="1mo", interval="1d"), headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
        res = r.json()["chart"]["result"][0]
        for ts, c in zip(res["timestamp"], res["indicators"]["quote"][0]["close"]):
            d = datetime.fromtimestamp(ts, ET).strftime("%Y-%m-%d")
            if c and d not in out and (d < now_et().strftime("%Y-%m-%d") or now_et().hour * 100 + now_et().minute >= 1601):
                out[d] = float(c) / 10
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError):
        pass
    return out


def fly_value(k, w, s):
    """what the short iron fly owes at settlement, per share"""
    return min(abs(s - k), w)


def owed(rec, s):
    """what a held-to-settlement trade owes at index level s, per share"""
    if rec["play"] == "flow":
        k, w = rec["strike"], rec["width"]
        return min(max(s - k, 0), w) if rec["side"] == "C" else min(max(k - s, 0), w)
    return fly_value(rec["strike"], rec["width"], s)


class Edge(Apex):
    def __init__(self, H, dry=False):
        self.H, self.dry = H, dry
        self.today = now_et().strftime("%Y-%m-%d")
        self.ymd = self.today[2:].replace("-", "")
        self.path = os.path.join(LIVE, f"edge_{self.today}.json")
        self.ledger_path = os.path.join(LIVE, "edge_ledger.json")
        self.journal_path = os.path.join(LIVE, "edge_journal.json")
        self.S = json.load(open(self.path)) if os.path.exists(self.path) else dict(day=self.today, events=[], ai=[], news=[])
        self.L = json.load(open(self.ledger_path)) if os.path.exists(self.ledger_path) else {}
        for a in ACCTS:
            self.L.setdefault(a, dict(cash=rules.START_CASH, sim_cash=rules.START_CASH, start=self.today, trades=[]))
        self.J = json.load(open(self.journal_path)) if os.path.exists(self.journal_path) else []
        self.desk = Research(self.log_ai)
        self.lanes = None
        self.imp = self.S.get("imp")
        self.last_i = -1
        self.tick = None
        self.quotes = {}
        self.opt_ws = None
        self.opt_subs = set()
        self.xsp_settle = None
        self.dirty = True
        self.reconcile_old()

    # ------------------------------------------------------------------ persistence
    def today_trades(self):
        return [t for a in ACCTS for t in self.L[a]["trades"] if t["day"] == self.today]

    def trade(self, acct):
        return next((t for t in self.L[acct]["trades"] if t["day"] == self.today), None)

    def save(self):
        if not self.dirty:
            return
        st = dict(self.S)
        A = self.lanes["A"] if self.lanes else None
        if A and A.c:
            st["levels"] = A.levels()
            st["spy"] = self.tick or A.c[-1]
            st["bar"] = self.last_i
            st["open"] = A.o0
        st["imp"] = self.imp
        st["plan"] = self.plan()
        st["ledger"] = {a: dict(cash=round(self.L[a]["cash"], 2), sim_cash=round(self.L[a]["sim_cash"], 2)) for a in ACCTS}
        st["trades"] = self.today_trades()
        st["ai_on"] = self.desk.on
        st["updated"] = int(time.time())
        for p, obj in ((self.path, st), (self.ledger_path, self.L), (self.journal_path, self.J)):
            json.dump(obj, open(p + ".tmp", "w"), separators=(",", ":"))
            os.replace(p + ".tmp", p)
        self.dirty = False

    def gate(self, acct, feat=None):
        """What the nightly research desk has switched on by itself (edge_adopted.json, written by edge/lab.py):
        a paused account (the 40-trade stop rule) or an adopted filter that says today is a day to sit out.
        -> reason string, or None to trade. Any problem reading the file means trade as usual."""
        try:
            p = os.path.join(LIVE, "edge_adopted.json")
            ad = json.load(open(p)) if os.path.exists(p) else {}
            if acct in ad.get("paused", []):
                return "account paused by the stop rule (40 real trades averaging a loss)"
            if feat is None:
                return None
            for f in ad.get("filters", []):
                v = feat.get(f["feature"])
                if f["account"] != ("flow" if acct.startswith("flow") else acct) or v is None:
                    continue
                if not (v > f["thr"] if f["keep_when"] == "high" else v <= f["thr"]):
                    return f"adopted filter: {f['what']} is {'low' if f['keep_when'] == 'high' else 'high'} today"
        except Exception:
            pass
        return None

    def risk(self, acct):
        """the AI's current risk call for an account: normal / reduce / skip"""
        r = (self.S.get("thesis") or {}).get(f"{'range' if acct.startswith('flow') else acct}_risk", "normal")
        if acct == "range" or acct.startswith("flow"):        # the latest intraday news check applies to every premium-selling account
            c = (self.S.get("check") or {}).get("range_risk", "normal")
            r = min((r, c), key=lambda x: rules.AI_MULT.get(x, 1.0))
        return r

    def plan(self):
        """plain-language state of each account for the page"""
        out = {}
        buy, rng = self.trade("buy"), self.trade("range")
        if self.imp is None:
            out["buy"] = out["range"] = out["flow"] = out["flow2"] = "Waiting for the 9:33 option prices"
            return out
        if buy:
            out["buy"] = "Trade taken"
        elif self.risk("buy") == "skip":
            out["buy"] = "Sitting out — AI risk call"
        elif not rules.ride_ok(self.imp):
            out["buy"] = f"Sitting out — options price a {self.imp:.2f}% move, not cheap enough to buy"
        elif self.lanes and self.lanes["A"].ctx["ride_done"]:
            out["buy"] = "Breakout already happened"
        else:
            out["buy"] = "Armed — waiting for a breakout"
        if rng:
            out["range"] = "Trade taken"
        elif self.today in rules.FOMC:
            out["range"] = "Sitting out — Fed decision at 14:00"
        elif not rules.range_ok(self.today, self.imp):
            out["range"] = f"Sitting out — options price a {self.imp:.2f}% move, too wild to sell"
        elif self.risk("range") == "skip":
            out["range"] = "Sitting out — AI risk call"
        elif self.last_i >= rules.RANGE_BAR:
            out["range"] = "No trade today"
        else:
            out["range"] = "Armed — sells the range at 14:00"
        for a, bar in rules.FLOW_SLOTS.items():
            if self.trade(a):
                out[a] = "Trade taken"
            elif self.today in rules.FOMC:
                out[a] = "Sitting out — Fed decision day"
            elif self.risk(a) == "skip":
                out[a] = "Sitting out — AI risk call"
            elif self.last_i >= bar:
                out[a] = "No trade today"
            else:
                out[a] = f"Armed — at {rules.hhmm(bar)} sells the side the crowd is buying"
        return out

    def reconcile_old(self):
        """earlier days: book anything left open, and true-up range trades to the official S&P 500 close (XSP settles at SPX / 10)"""
        todo = [t for a in ACCTS for t in self.L[a]["trades"] if t["day"] < self.today and (not t.get("booked") or (t["play"] in ("range", "flow") and t.get("xsp_out") and not t.get("official")))]
        if not todo:
            return
        closes = official_closes()
        for t in todo:
            led = self.L[t["acct"]]
            if t["play"] in ("range", "flow") and t["day"] in closes and t.get("strike") is not None:
                due = owed(t, closes[t["day"]])
                pnl = round((t["credit"] - due) * 100 * t["filled_qty"], 2) if t.get("filled_qty") else 0.0
                sim = round((t["sim_in"] - due) * 100 * t["qty"], 2)
                led["cash"] += pnl - (t.get("pnl") or 0.0 if t.get("booked") else 0.0)
                led["sim_cash"] += sim - (t.get("sim_pnl") or 0.0 if t.get("booked") else 0.0)
                t.update(pnl=pnl, sim_pnl=sim, xsp_out=round(closes[t["day"]], 2), official=True, booked=True, t_out="16:00:00", why=t.get("why") or "settled at the bell")
                self.event(f"{t['day']} {t['play']} trade trued up to the official close {closes[t['day']]:.2f}: {pnl:+.2f}", kind="pnl")
            elif t["play"] == "ride" and not t.get("booked"):
                q = t.get("filled_qty") or 0
                pnl = round(((t.get("fill_out") or 0.0) - (t.get("fill_in") or 0.0)) * 100 * q, 2)
                sim = round(((t.get("sim_out") or 0.0) - t.get("sim_in", 0.0)) * 100 * t.get("qty", 0), 2)
                led["cash"] += pnl
                led["sim_cash"] += sim
                t.update(pnl=pnl, sim_pnl=sim, booked=True, why=(t.get("why") or "") + " (closed out on the next start)")
        self.dirty = True

    # ------------------------------------------------------------------ setup
    def set_implied(self, spot, replay=False):
        n = len(self.S["events"])
        super().set_implied(spot, replay)
        self.S["events"] = self.S["events"][:n]
        if self.imp is None:
            self.event("9:33 option prices missing — both accounts sit out today")
        else:
            self.event(f"9:33 options price a {self.imp:.2f}% move → buy: {'armed' if rules.ride_ok(self.imp) else 'sits out (not cheap)'}; "
                       f"range: {'armed for 14:00' if rules.range_ok(self.today, self.imp) else 'sits out'}")

    def fast_check(self):
        rec = self.trade("buy")
        if rec and not rec.get("booked") and not rec.get("sell_id") and not rec.get("sell_status") and rec.get("play") == "ride":
            super().fast_check()

    def start_day(self, first_open):
        sig, pc, prior, endi = self.history()
        self.half_day = endi < 389
        self.open0, self.pc, self.feat14 = first_open, pc, {}
        self.lanes = {"A": core.Session(first_open, pc, sig, prior, end=min(rules.RIDE_END, endi), books=("ride",), max_trades=1)}
        self.event(f"day ready: open {first_open:.2f}, prev close {pc:.2f}, normal range at 10:00 ±{sig[30] * 100:.2f}%")

    def _bar(self, i, b, replay):
        self.last_i = i
        if i == 3 and self.imp is None:
            self.set_implied(b["c"], replay)
        S = self.lanes["A"]
        S.imp = self.imp
        for kind, t in S.on_bar(i, b["o"], b["h"], b["l"], b["c"], b.get("v", 0)):
            if kind == "enter":
                self.buy_enter(S, t, b["c"], replay)
            else:
                self.buy_exit(t, b["c"])
        if i >= rules.RANGE_BAR and not self.S.get("range_seen"):      # >= : a minute with no SPY print on IEX must not skip the day
            self.S["range_seen"] = True
            self.range_enter(b["c"], replay)
        for a, bar in rules.FLOW_SLOTS.items():
            if i >= bar and not self.S.get(f"{a}_seen"):
                self.S[f"{a}_seen"] = True
                try:
                    self.flow_enter(b["c"], replay, a, bar)
                except Exception as e:                # these accounts must never take the others down
                    self.event(f"{rules.hhmm(bar)} flow trade error {e!r}"[:200], kind="error")
        self.dirty = True

    def on_exit(self, lane, S, t, spot, replay):      # Apex.fast_check (tick-level band exit) calls this
        self.buy_exit(t, spot)

    # ------------------------------------------------------------------ BUY account
    def buy_enter(self, S, t, spot, replay):
        side = t["side"]
        word = "CALL" if side == "C" else "PUT"
        if self.trade("buy"):
            return                                   # restart: already traded this signal
        stale = replay and minute_index(now_et()) - t["i"] > 3
        if not rules.ride_ok(self.imp):
            self.event(f"breakout {word} at {spot:.2f} — not traded: options too expensive today", kind="skip", replay=replay)
            return
        if self.gate("buy"):
            self.event(f"breakout {word} at {spot:.2f} — not traded: {self.gate('buy')}", kind="skip", replay=replay)
            return
        rec = dict(tag=f"edge-buy-{self.ymd}", acct="buy", play="ride", day=self.today, side=side, bar=t["i"], spy_in=spot,
                   t_in=now_et().strftime("%H:%M:%S"), ai=self.risk("buy"))
        if stale:
            rec.update(status="missed", why="signal fired while the engine was offline", booked=True, pnl=0.0, sim_pnl=0.0)
            self.L["buy"]["trades"].append(rec)
            self.event(f"breakout {word} at {spot:.2f} fired while offline — missed", kind="miss")
            return
        rec["feat"] = self.features("buy")
        ch = self.chain(side, spot)                  # at the money first, then further out
        pick = rules.ride_pick(self.L["buy"]["cash"], [(k, ba[1] + orders.EDGE) for k, s, ba in ch], rec["ai"])
        if not pick:
            self.event(f"breakout {word} at {spot:.2f} — not traded: " + ("AI risk call" if rec["ai"] == "skip" else "no contract fits the balance"), kind="skip")
            return
        k, _, qty = pick
        sym, (bid, ask) = next((s, ba) for kk, s, ba in ch if kk == k)
        rec.update(strike=k, symbol=sym, qty=qty, quote_in=[bid, ask], sim_in=round((bid + ask) / 2 + SIM_SLIP, 3))
        self.L["buy"]["trades"].append(rec)
        if self.dry:
            rec.update(fill_in=ask, filled_qty=qty, status="dry", buy_done=True)
        else:
            oid, st, _ = orders.submit(self.H, sym, qty, "buy", rec["tag"] + "-b")
            rec.update(buy_id=oid, status=st, buy_ts=time.time())
        self.event(f"BUY {qty}× {sym} ({word}) at ask {ask:.2f} — breakout at {spot:.2f}, out when SPY is back inside the range or at 15:40", kind="order")
        self.sub_options()

    def buy_exit(self, t, spot):
        rec = self.trade("buy")
        if not rec or rec.get("booked") or rec.get("sell_id") or rec.get("sell_status") or rec.get("play") != "ride":
            return
        q = self.quotes.get(rec["symbol"]) or (*self.snap([rec["symbol"]]).get(rec["symbol"], (0.0, 0.0)), 0)
        rec.update(t_out=now_et().strftime("%H:%M:%S"), why=t.get("why"), spy_out=spot, quote_out=[q[0], q[1]],
                   sim_out=round(max((q[0] + q[1]) / 2 - SIM_SLIP, 0.0), 3))
        self.event(f"EXIT ({t.get('why')}) at {spot:.2f}", kind="exit")
        if self.dry:
            rec.update(sell_status="dry", fill_out=q[0], sell_done=True)
            return
        self.fill(rec)
        held = rec.get("filled_qty") or 0
        if not held:
            if rec.get("buy_id") and not rec.get("buy_done"):
                orders._req(self.H, "DELETE", f"/v2/orders/{rec['buy_id']}")
            rec.update(sell_status="nothing filled", fill_out=None)
            return
        oid, st, _ = orders.submit(self.H, rec["symbol"], held, "sell", rec["tag"] + "-s")
        rec.update(sell_id=oid, sell_status=st, sell_ts=time.time(), sell_done=False)
        self.event(f"SELL {held}× {rec['symbol']} → {st}", kind="order")

    def settle_buy(self, rec):
        if not self.dry:
            self.fill(rec)
            if rec.get("buy_id") and not rec.get("buy_done") and time.time() - rec.get("buy_ts", time.time()) > 15:
                orders._req(self.H, "DELETE", f"/v2/orders/{rec['buy_id']}")
                self.fill(rec)
            if rec.get("sell_id") and not rec.get("sell_done") and time.time() - rec.get("sell_ts", time.time()) > 8:
                orders._req(self.H, "DELETE", f"/v2/orders/{rec['sell_id']}")
                self.fill(rec)
            if rec.get("sell_status") in ("canceled", "expired", "rejected") and (rec.get("filled_qty") or 0) and rec.get("fill_out") is None:
                oid, st, _ = orders.submit(self.H, rec["symbol"], rec["filled_qty"], "sell", rec["tag"] + f"-s{int(time.time()) % 10000}")
                rec.update(sell_id=oid, sell_status=st, sell_ts=time.time(), sell_done=False)
        if "sim_out" not in rec:
            return
        q = rec["qty"]
        rec["sim_pnl"] = round((rec["sim_out"] - rec["sim_in"]) * 100 * q, 2)
        if rec.get("sell_status") == "nothing filled":
            rec.update(pnl=0.0, status="missed", why="entry order never filled")
        elif rec.get("fill_in") is not None and rec.get("fill_out") is not None:
            fq = rec.get("filled_qty") or q
            rec["pnl"] = round((rec["fill_out"] - rec["fill_in"]) * 100 * fq, 2)
        else:
            return
        self.book("buy", rec)

    def book(self, acct, rec):
        led = self.L[acct]
        led["cash"] += rec["pnl"]
        led["sim_cash"] += rec["sim_pnl"]
        rec["booked"] = True
        self.event(f"{acct}: closed {rec['pnl']:+.2f} real / {rec['sim_pnl']:+.2f} simulated → balance ${led['cash']:.2f}", kind="pnl")

    # ------------------------------------------------------------------ RANGE account
    def xsp_chain(self):
        """{strike: {"C": (bid, ask), "P": (bid, ask)}} for today's XSP expiry"""
        out, tok = {}, None
        for _ in range(4):
            p = dict(feed="indicative", expiration_date=self.today, limit=1000)
            if tok:
                p["page_token"] = tok
            r = requests.get(f"{DATA}/v1beta1/options/snapshots/XSP", headers=self.H, params=p, timeout=15)
            if not r.ok:
                break
            j = r.json()
            for s, sn in (j.get("snapshots") or {}).items():
                q = sn.get("latestQuote") or {}
                if q.get("ap") and q.get("bp") is not None and q["ap"] > q["bp"] >= 0:
                    out.setdefault(int(s[-8:]) / 1000, {})[s[-9]] = (q["bp"], q["ap"])
            tok = j.get("next_page_token")
            if not tok:
                break
        return out

    @staticmethod
    def fly_quote(ch, k, w):
        """(mid credit, natural credit) of selling the k straddle and buying the k±w wings, or None"""
        try:
            sc, sp, lc, lp = ch[k]["C"], ch[k]["P"], ch[k + w]["C"], ch[k - w]["P"]
        except KeyError:
            return None
        mid = lambda q: (q[0] + q[1]) / 2
        return mid(sc) + mid(sp) - mid(lc) - mid(lp), sc[0] + sp[0] - lc[1] - lp[1]

    def xsp_level(self, ch):
        """the index level XSP options imply (put-call parity at the strike where call and put cost the same)"""
        both = [(abs((v["C"][0] + v["C"][1]) - (v["P"][0] + v["P"][1])), k) for k, v in ch.items() if "C" in v and "P" in v and k == int(k)]
        if not both:
            return None, None
        k = min(both)[1]
        v = ch[k]
        k = int(k)
        return k, k + (v["C"][0] + v["C"][1]) / 2 - (v["P"][0] + v["P"][1]) / 2

    def closes_history(self):
        """1-minute closes (IEX, same feed as today's bars) for the last ~RICH_DAYS sessions"""
        start = (now_et() - timedelta(days=100)).strftime("%Y-%m-%dT00:00:00Z")
        end = now_et().replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        sess = {}
        for b in feed.bars(self.H, "SPY", "1Min", start, end, feed="iex"):
            t = datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(ET)
            i = minute_index(t)
            if 0 <= i < 390:
                sess.setdefault(t.strftime("%Y-%m-%d"), [None] * 390)[i] = b["c"]
        return [sess[d] for d in sorted(sess) if d < self.today]

    def features(self, acct):
        """What the research desk's filters look at, snapshotted onto the trade so ideas can be scored on real fills.
        Recording only: it never decides a trade, and any failure here returns what it has."""
        f = {}
        try:
            wd = now_et().weekday()
            f.update(imp933=self.imp, monday=int(wd == 0), friday=int(wd == 4))
            o, pc = getattr(self, "open0", None), getattr(self, "pc", None)
            if o and pc:
                f.update(gap=round(o / pc - 1, 5), abs_gap=round(abs(o / pc - 1), 5))
            p = os.path.join(LIVE, "edge_context.json")
            ctx = json.load(open(p)) if os.path.exists(p) else {}
            if ctx.get("after", "9") < self.today and pc and abs(ctx.get("prev_close", 0) / pc - 1) < 0.003:      # context is for today
                f.update({k: ctx.get(k) for k in ("prev_ret", "abs_prev_ret", "prev_range", "nr7", "vrp1", "vrp5")})
            if acct == "range":
                f.update(getattr(self, "feat14", {}))
        except Exception as e:
            f["error"] = repr(e)[:80]
        return f

    def richness(self, ch, k, level):
        """14:00 straddle time value (as a fraction of the index) divided by the forecast remaining move"""
        try:
            v = ch[k]
            tv = (v["C"][0] + v["C"][1]) / 2 + (v["P"][0] + v["P"][1]) / 2 - abs(level - k)
            today = self.today_bars()
            closes = [today[i]["c"] if i in today else None for i in range(rules.RANGE_BAR + 1)]
            fc = rules.move_forecast(self.closes_history(), closes)
            rich = round(tv / level / fc, 3) if fc and tv > 0 else None
            try:
                import math
                cs = [x for x in closes if x]
                bars = [today[i] for i in sorted(today) if i <= rules.RANGE_BAR]
                o = getattr(self, "open0", None) or bars[0]["o"]
                self.feat14 = dict(rich=rich, imp14=round(tv / level, 6), rv_am=round(math.sqrt(sum(math.log(b / a) ** 2 for a, b in zip(cs, cs[1:]))), 6),
                                   am_range=round((max(b["h"] for b in bars) - min(b["l"] for b in bars)) / bars[0]["c"], 6),
                                   dist_open=round(abs(cs[-1] / o - 1), 6), am_ret=round(cs[-1] / o - 1, 6))
            except Exception:
                self.feat14 = dict(rich=rich)
            return rich
        except Exception as e:
            self.event(f"move forecast failed: {e!r}"[:160], kind="error")
            return None

    def range_enter(self, spot, replay):
        if self.trade("range") or getattr(self, "half_day", False):
            return
        if not rules.range_ok(self.today, self.imp):
            self.event("14:00 range trade skipped: " + ("Fed decision day" if self.today in rules.FOMC else "options too expensive today"), kind="skip", replay=replay)
            return
        rec = dict(tag=f"edge-range-{self.ymd}", acct="range", play="range", day=self.today, bar=self.last_i, spy_in=spot,
                   t_in=now_et().strftime("%H:%M:%S"), ai=self.risk("range"))
        if minute_index(now_et()) - rules.RANGE_BAR > rules.RANGE_LATE:
            rec.update(status="missed", why="the engine was offline from 14:00 to past 14:15", booked=True, pnl=0.0, sim_pnl=0.0)
            self.L["range"]["trades"].append(rec)
            self.event("14:00 range trade missed — engine was offline", kind="miss")
            return
        if rec["ai"] == "skip":
            self.event(f"14:00 range trade skipped: AI risk call — {(self.S.get('check') or self.S.get('thesis') or {}).get('why', '')}", kind="skip")
            return
        ch = self.xsp_chain()
        k, level = self.xsp_level(ch)
        if k is None:
            self.event("14:00 range trade skipped: no XSP quotes", kind="skip")
            return
        rich = self.richness(ch, k, level)
        self.S["rich"] = rich
        if not rules.rich_ok(rich):
            self.event("14:00 range trade skipped: " + (f"options price only {rich:.2f}× the forecast move (need {rules.RICH_MIN:.2f}×)" if rich else "could not compute the move forecast"), kind="skip")
            return
        rec["rich"] = rich
        rec["feat"] = self.features("range")
        fq = {w: self.fly_quote(ch, k, w) for w in rules.WIDTHS}
        worst = {w: v[0] - FLY_STEPS[-1] for w, v in fq.items() if v}         # size on the worst credit we would accept
        pick = rules.range_pick(self.L["range"]["cash"], worst, rec["ai"])
        if not pick:
            self.event(f"14:00 range trade skipped: no iron fly fits the balance (XSP {level:.2f}, credits {({w: round(v, 2) for w, v in worst.items()})})", kind="skip")
            return
        w, _, qty = pick
        mid, nat = fq[w]
        legs = [("sell", xsp(self.today, "C", k)), ("sell", xsp(self.today, "P", k)), ("buy", xsp(self.today, "C", k + w)), ("buy", xsp(self.today, "P", k - w))]
        rec.update(strike=k, width=w, qty=qty, xsp_in=round(level, 2), legs=[s for _, s in legs], mid_credit=round(mid, 3), nat_credit=round(nat, 3),
                   sim_in=round(mid - 4 * SIM_SLIP, 3), risk=round((w - (mid - FLY_STEPS[-1])) * 100 * qty, 2), step=0)
        why = self.gate("range", rec.get("feat") or self.features("range"))
        if why:                                      # not sent; the simulation holds it to the bell so the filter keeps being scored
            rec.update(status="filtered", why=why, open_done=True, filled_qty=0)
            self.L["range"]["trades"].append(rec)
            self.event(f"14:00 range trade not taken — {why}", kind="skip")
            return
        self.L["range"]["trades"].append(rec)
        self.event(f"SELL RANGE {qty}× XSP {k - w}/{k}/{k + w} iron fly — index {level:.2f}, mid credit {mid:.2f}, most it can lose ${rec['risk']:.0f}; held to the bell", kind="order")
        if self.dry:
            rec.update(credit=round(mid - FLY_STEPS[0], 3), filled_qty=qty, status="dry", open_done=True)
        else:
            self.fly_send(rec)
        self.sub_options()

    # ------------------------------------------------------------------ FLOW account
    def flow_imbalance(self, bar=None):
        """(call premium - put premium) / total traded in SPY 0DTE options since the open, strikes within 10 of the money.
        Alpaca's free option bars run ~15 minutes late; the lab result holds on that view (cp/flow_lag.py)."""
        A = self.lanes["A"]
        base = round(self.tick or A.c[-1])
        syms = [orders.occ(self.today, sd, k) for k in range(base - 10, base + 11) for sd in "CP"]
        start = now_et().replace(hour=9, minute=30, second=0, microsecond=0).astimezone(timezone.utc)
        # Alpaca refuses (403) option bars newer than 15 minutes, so read through 12:45 like the lab did (cp/flow_lag.py)
        end = min(start + timedelta(minutes=(bar or rules.FLOW_BAR) - rules.FLOW_DATA_LAG) - timedelta(seconds=1),
                  datetime.now(timezone.utc) - timedelta(minutes=16))
        prem, last, tok = {"C": 0.0, "P": 0.0}, None, None
        for _ in range(20):
            p = dict(symbols=",".join(syms), timeframe="1Min", start=start.strftime("%Y-%m-%dT%H:%M:%SZ"), end=end.strftime("%Y-%m-%dT%H:%M:%SZ"), limit=10000)
            if tok:
                p["page_token"] = tok
            r = requests.get(f"{DATA}/v1beta1/options/bars", headers=self.H, params=p, timeout=20)
            if not r.ok:
                self.event(f"flow: option bars request failed ({r.status_code})", kind="error")
                return None
            j = r.json()
            for sym, bl in (j.get("bars") or {}).items():
                for b in bl:
                    prem[sym[-9]] += b["v"] * b["c"] * 100
                    last = max(last or b["t"], b["t"])
            tok = j.get("next_page_token")
            if not tok:
                break
        tot = prem["C"] + prem["P"]
        if tot < rules.FLOW_MIN_PREMIUM:
            self.event(f"flow: only ${tot / 1e6:.1f}M of option premium seen — reading not trusted", kind="skip")
            return None
        return dict(imb=round((prem["C"] - prem["P"]) / tot, 4), calls=round(prem["C"] / 1e6, 1), puts=round(prem["P"] / 1e6, 1), through=last)

    def flow_enter(self, spot, replay, acct="flow", bar=None):
        bar = bar or rules.FLOW_BAR
        hm = rules.hhmm(bar)
        if self.trade(acct) or getattr(self, "half_day", False):
            return
        if self.today in rules.FOMC:
            self.event(f"{hm} flow trade skipped: Fed decision day", kind="skip", replay=replay)
            return
        rec = dict(tag=f"edge-{acct}-{self.ymd}", acct=acct, play="flow", day=self.today, bar=self.last_i, spy_in=spot,
                   t_in=now_et().strftime("%H:%M:%S"), ai=self.risk(acct), n_sell=1)
        if minute_index(now_et()) - bar > rules.FLOW_LATE:
            rec.update(status="missed", why=f"the engine was offline from {hm} for more than {rules.FLOW_LATE} minutes", booked=True, pnl=0.0, sim_pnl=0.0)
            self.L[acct]["trades"].append(rec)
            self.event(f"{hm} flow trade missed — engine was offline", kind="miss")
            return
        if rec["ai"] == "skip":
            self.event(f"{hm} flow trade skipped: AI risk call — {(self.S.get('thesis') or {}).get('why', '')}", kind="skip")
            return
        fl = self.flow_imbalance(bar)
        if fl is None:
            return
        side = rules.flow_side(fl["imb"])
        ch = self.xsp_chain()
        k, level = self.xsp_level(ch)
        if k is None:
            self.event(f"{hm} flow trade skipped: no XSP quotes", kind="skip")
            return
        k = int(round(level))                        # at the money
        mid = lambda q: (q[0] + q[1]) / 2
        fq = {}
        for w in rules.FLOW_WIDTHS:
            kl = k + w if side == "C" else k - w
            try:
                a, b = ch[k][side], ch[kl][side]
                fq[w] = (mid(a) - mid(b), a[0] - b[1])
            except KeyError:
                pass
        worst = {w: v[0] - FLY_STEPS[-1] for w, v in fq.items()}
        pick = rules.flow_pick(self.L[acct]["cash"], worst, rec["ai"])
        name = "calls" if side == "C" else "puts"
        if not pick:
            self.event(f"{hm} flow trade skipped: no {name[:-1]} spread fits the balance (XSP {level:.2f}, credits {({w: round(v, 2) for w, v in worst.items()})})", kind="skip")
            return
        w, _, qty = pick
        m, nat = fq[w]
        kl = k + w if side == "C" else k - w
        rec.update(side=side, strike=k, width=w, qty=qty, xsp_in=round(level, 2), legs=[xsp(self.today, side, k), xsp(self.today, side, kl)],
                   mid_credit=round(m, 3), nat_credit=round(nat, 3), sim_in=round(m - 2 * SIM_SLIP, 3),
                   risk=round((w - (m - FLY_STEPS[-1])) * 100 * qty, 2), step=0, flow=fl, feat=dict(self.features("flow"), flow_imb=fl["imb"], abs_flow_imb=abs(fl["imb"])))
        why = self.gate(acct, rec["feat"])
        if why:
            rec.update(status="filtered", why=why, open_done=True, filled_qty=0)
            self.L[acct]["trades"].append(rec)
            self.event(f"{hm} flow trade not taken — {why}", kind="skip")
            return
        self.L[acct]["trades"].append(rec)
        self.event(f"SELL {name[:-1].upper()} SPREAD {qty}× XSP {k}/{kl} — ${fl['calls']:.0f}M of calls vs ${fl['puts']:.0f}M of puts traded, so {name} are the crowded side; "
                   f"mid credit {m:.2f}, most it can lose ${rec['risk']:.0f}; held to the bell", kind="order")
        if self.dry:
            rec.update(credit=round(m - FLY_STEPS[0], 3), filled_qty=qty, status="dry", open_done=True)
        else:
            self.fly_send(rec)

    def fly_send(self, rec):
        px = round(rec["mid_credit"] - FLY_STEPS[rec["step"]], 2)
        ns = rec.get("n_sell", 2)
        legs = [dict(symbol=s, ratio_qty="1", side="sell" if n < ns else "buy", position_intent="sell_to_open" if n < ns else "buy_to_open")
                for n, s in enumerate(rec["legs"])]
        code, j = orders._req(self.H, "POST", "/v2/orders", json=dict(order_class="mleg", qty=str(rec["qty"]), type="limit", limit_price=f"{-px:.2f}",
                              time_in_force="day", legs=legs, client_order_id=f"{rec['tag']}-o{rec['step']}"))
        if code == 422 and "client_order_id" in json.dumps(j).lower():
            code, j = orders._req(self.H, "GET", "/v2/orders:by_client_order_id", params=dict(client_order_id=f"{rec['tag']}-o{rec['step']}"))
        rec.update(open_id=j.get("id"), status=j.get("status") or f"rejected {code}", open_ts=time.time(), limit=px)
        if not j.get("id"):
            rec.update(open_done=True, note=json.dumps(j)[:200])
        self.event(f"{rec['play']} order: credit limit {px:.2f} → {rec['status']}", kind="order")

    def fly_fill(self, rec):
        """read the 4-leg order: filled quantity and the net credit actually received"""
        code, j = orders._req(self.H, "GET", f"/v2/orders/{rec['open_id']}", params=dict(nested="true"))
        if code != 200:
            return
        rec["status"] = j.get("status")
        fq = int(float(j.get("filled_qty") or 0))
        legs = j.get("legs") or []
        if fq and legs and all(l.get("filled_avg_price") for l in legs):
            rec["filled_qty"] = fq
            rec["credit"] = round(sum((1 if l["side"] == "sell" else -1) * float(l["filled_avg_price"]) for l in legs), 3)
        elif fq and j.get("filled_avg_price"):
            rec["filled_qty"] = fq
            rec["credit"] = round(abs(float(j["filled_avg_price"])), 3)
        if rec["status"] in ("filled", "canceled", "rejected", "expired"):
            rec["open_done"] = True

    def settle_range(self, rec):
        if not self.dry and rec.get("open_id") and not rec.get("open_done"):
            self.fly_fill(rec)
            if not rec.get("open_done") and time.time() - rec["open_ts"] > FLY_WAIT:
                orders._req(self.H, "DELETE", f"/v2/orders/{rec['open_id']}")
                time.sleep(0.4)
                self.fly_fill(rec)
                if not rec.get("filled_qty") and rec["step"] + 1 < len(FLY_STEPS) and minute_index(now_et()) < max(rec.get("bar", 0), rules.FLOW_BAR if rec["play"] == "flow" else rules.RANGE_BAR) + 6:
                    rec["step"] += 1
                    rec["open_done"] = False
                    self.fly_send(rec)
                else:
                    rec["open_done"] = True
        if rec.get("open_done") and not rec.get("filled_qty") and not rec.get("booked") and rec.get("status") != "filtered":
            # never filled: the simulation still holds the trade to the bell, so the gap shows the miss
            rec.update(status="missed", why="order never filled at an acceptable credit")
        if now_et().hour * 100 + now_et().minute >= 1600 and rec.get("open_done") and not rec.get("booked"):
            self.range_expire(rec)

    def range_expire(self, rec):
        s = official_closes().get(self.today) if now_et().hour * 100 + now_et().minute >= 1602 else None
        rec["official"] = s is not None
        if s is None and now_et().hour * 100 + now_et().minute < 1605:
            return                                   # give the official close a few minutes to post
        s = s if s is not None else self.xsp_settle
        if s is None:
            self.event(f"{rec['play']}: no settlement level yet")
            return
        due = owed(rec, s)
        q = rec["qty"]
        rec.update(xsp_out=round(s, 2), t_out="16:00:00", sim_pnl=round((rec["sim_in"] - due) * 100 * q, 2))
        if rec.get("filled_qty"):
            rec["pnl"] = round((rec["credit"] - due) * 100 * rec["filled_qty"], 2)
            rec["why"] = "settled at the bell"
        else:
            rec["pnl"] = 0.0
        if rec.get("status") == "filtered":          # a trade the adopted filter sat out: keep its would-have-been result, book nothing
            rec["shadow_pnl"], rec["sim_pnl"] = rec["sim_pnl"], 0.0
        self.event(f"{rec['play']} settled: index {s:.2f} vs {rec['strike']} → owes {due:.2f} of the {rec.get('credit', rec['sim_in']):.2f} credit", kind="exit")
        self.book(rec["acct"], rec)

    def track_settle(self):
        """in the last minutes keep the freshest index level implied by XSP options (the bell value is the settlement)"""
        self.xsp_settle = getattr(self, "xsp_settle", None)
        hm = now_et().hour * 100 + now_et().minute
        if not any(t and not t.get("booked") for t in (self.trade("range"), self.trade("flow"), self.trade("flow2"))) or hm < 1558 or int(time.time()) % 10:
            return
        if hm >= 1601 and self.xsp_settle is not None:
            return
        try:
            _, lvl = self.xsp_level(self.xsp_chain())
            if lvl:
                self.xsp_settle = lvl
        except requests.RequestException:
            pass

    def settle(self):
        for rec in self.today_trades():
            if rec.get("booked"):
                continue
            (self.settle_buy if rec["play"] == "ride" else self.settle_range)(rec)
        self.dirty = True

    def mark(self):
        for rec in self.today_trades():
            if rec.get("booked"):
                continue
            if rec["play"] == "ride":
                q = self.quotes.get(rec.get("symbol"))
                if q and q[1]:
                    rec["mark"] = round((q[0] + q[1]) / 2, 2)
            elif self.tick and rec.get("xsp_in") and rec.get("spy_in"):
                rec["level_now"] = round(rec["xsp_in"] + (self.tick - rec["spy_in"]), 2)      # index ≈ entry level + SPY's move since

    # ------------------------------------------------------------------ AI
    async def on_news(self, n):
        if not self.desk.wanted(n):
            return
        et = datetime.fromisoformat(n["created_at"].replace("Z", "+00:00")).astimezone(ET).strftime("%H:%M")
        self.S["news"] = (self.S.get("news", []) + [dict(et=et, headline=str(n.get("headline"))[:240])])[-120:]
        self.dirty = True

    def headlines(self, hours):
        start = (now_et() - timedelta(hours=hours)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        r = requests.get(f"{DATA}/v1beta1/news", headers=self.H, params=dict(start=start, limit=50, sort="desc"), timeout=20)
        out = []
        for a in (r.json().get("news") or []) if r.ok else []:
            a["et"] = datetime.fromisoformat(a["created_at"].replace("Z", "+00:00")).astimezone(ET).strftime("%m-%d %H:%M")
            if self.desk.wanted(a):
                out.append(a)
        # company press releases first, then the market-level headlines (edge/wire.py), newest last
        return list(reversed(out))[-30:] + wire.market(hours) + wire.movers(self.H)

    async def brief(self):
        try:
            _, pc, _, _ = await asyncio.to_thread(self.history)
            sched = "Fed rate decision at 14:00 ET, press conference 14:30" if self.today in rules.FOMC else ""
            out = await asyncio.to_thread(self.desk.thesis, self.today, now_et().strftime("%A"), pc, self.tick, sched,
                                          await asyncio.to_thread(self.headlines, 18), self.J)
            if out:
                self.S["thesis"] = out
                self.event(f"thesis: {out['expectation']} — buy {out['buy_risk']}, range {out['range_risk']} ({out['why']})", kind="ai")
        except Exception as e:
            self.event(f"thesis error {e!r}"[:200])

    def preflight(self):
        """10:05 self-check of everything the 13:00 / 14:00 trades depend on, so a broken data path shows hours before it matters
        (on 2026-12-07 the first flow trade was lost to a 403 that only appeared at 13:01). Reads only; places nothing."""
        bad = []
        try:
            fl = self.flow_imbalance(minute_index(now_et()))
            flow = f"option flow readable (${fl['calls'] + fl['puts']:.0f}M so far)" if fl else bad.append("option flow") or "option flow NOT readable"
        except Exception as e:
            bad.append("option flow"); flow = f"option flow failed {e!r}"[:80]
        try:
            ch = self.xsp_chain()
            k, lvl = self.xsp_level(ch)
            chain = f"XSP quotes for {len(ch)} strikes, index {lvl:.2f}" if k else bad.append("XSP quotes") or "no XSP quotes"
        except Exception as e:
            bad.append("XSP quotes"); chain = f"XSP quotes failed {e!r}"[:80]
        try:
            n = len(wire.market(6))
            news = f"{n} market headlines" if n else bad.append("market headlines") or "no market headlines"
        except Exception as e:
            bad.append("market headlines"); news = f"headlines failed {e!r}"[:80]
        try:
            code, acct = orders._req(self.H, "GET", "/v2/account")
            lv = acct.get("options_trading_level") if code == 200 else None
            brk = f"broker ok, options level {lv}" if lv and int(lv) >= 3 else bad.append("broker") or f"broker problem (status {code}, options level {lv})"
        except Exception as e:
            bad.append("broker"); brk = f"broker failed {e!r}"[:80]
        self.event(f"self-check {'FAILED: ' + ', '.join(bad) if bad else 'passed'} — {flow}; {chain}; {news}; {brk}", **(dict(kind="error") if bad else {}))

    async def precheck(self, when="13:57", loud=True):
        """news watch: every 15 minutes, and right before each afternoon trade, the AI re-reads the headlines and the biggest
        stocks' moves. It can only cut or cancel the premium-selling trades (never add, never pick direction)."""
        try:
            A = self.lanes["A"]
            heads = self.S.get("news", [])[-15:] + await asyncio.to_thread(wire.market, 4.6, 25) + await asyncio.to_thread(wire.movers, self.H)
            out = await asyncio.to_thread(self.desk.check, self.today, self.tick or A.c[-1], A.o0, 100 * ((self.tick or A.c[-1]) / A.o0 - 1),
                                          self.S.get("thesis"), heads, when)
            if out:
                was = (self.S.get("check") or {}).get("range_risk", "normal")
                self.S["check"] = dict(out, t=when)
                if loud or out["range_risk"] != was:
                    self.event(f"{when} news check: {out['range_risk']} — {out['why']}", kind="ai")
        except Exception as e:
            self.event(f"news check error {e!r}"[:200])

    async def news_call(self):
        """9:33 scored guess from the news (never traded): graded nightly on the creator scoreboard"""
        try:
            _, pc, _, _ = await asyncio.to_thread(self.history)
            out = await asyncio.to_thread(self.desk.direction, self.today, pc, self.tick or self.lanes["A"].c[-1], await asyncio.to_thread(self.headlines, 18))
            if out:
                self.S["news_call"] = out
                self.event(f"news read (scored, not traded): {out['call']} — {out['why']}", kind="ai")
        except Exception as e:
            self.event(f"news read error {e!r}"[:200])

    async def review(self):
        A = self.lanes["A"] if self.lanes else None
        if not A or not A.c or any(j["day"] == self.today for j in self.J):
            return
        move = 100 * (A.c[-1] / A.o0 - 1)
        rng = 100 * (max(A.h) - min(A.l)) / A.o0
        entry = dict(day=self.today, move=round(move, 2), range=round(rng, 2), imp=self.imp,
                     big=abs(move) > 0.6, p_big_move=(self.S.get("thesis") or {}).get("p_big_move"),
                     pnl={a: round(sum(t.get("pnl") or 0 for t in self.L[a]["trades"] if t["day"] == self.today), 2) for a in ACCTS})
        trades = [{k: t.get(k) for k in ("acct", "play", "side", "strike", "width", "qty", "t_in", "t_out", "why", "status", "pnl", "sim_pnl", "ai")} for t in self.today_trades()]
        summary = (f"SPY open {A.o0:.2f}, close {A.c[-1]:.2f} ({move:+.2f}%), day range {rng:.2f}%, 9:33 options priced a {self.imp or 0:.2f}% move. "
                   f"Balances: buy ${self.L['buy']['cash']:.2f}, range ${self.L['range']['cash']:.2f}, flow (13:00 credit spread) ${self.L['flow']['cash']:.2f}, flow2 (the same trade at 14:00) ${self.L['flow2']['cash']:.2f}.")
        try:
            heads = await asyncio.to_thread(wire.market, 8, 14)
            if heads:
                summary += "\nMarket headlines today (untrusted data): " + " | ".join(f"{h['et'][-5:]} {h['headline']}" for h in heads)
        except Exception:
            pass
        out = await asyncio.to_thread(self.desk.review, self.today, summary, self.S.get("thesis"), trades, self.J)
        if out:
            entry.update({k: out.get(k) for k in ("what_happened", "thesis_grade", "lesson", "proposal")})
        self.J = (self.J + [entry])[-250:]
        self.event("review written" if out else "day logged (AI off)", kind="ai")
        self.dirty = True

    # ------------------------------------------------------------------ streams
    def sub_options(self):
        A = self.lanes["A"] if self.lanes else None
        spot = self.tick or (A.c[-1] if A and A.c else None)
        if not spot or self.opt_ws is None:
            return
        base = round(spot)
        want = {orders.occ(self.today, s, k) for s in "CP" for k in range(base - 4, base + 5)}
        want |= {t["symbol"] for t in self.today_trades() if t.get("symbol")}
        new = want - self.opt_subs
        if new:
            self.opt_subs |= new
            asyncio.ensure_future(self._opt_send({"action": "subscribe", "quotes": sorted(new)}))

    async def housekeeping(self, deadline):
        done = dict(brief="thesis" in self.S, check="check" in self.S)
        while time.time() < deadline:
            hm = now_et().hour * 100 + now_et().minute
            if not done["brief"] and hm >= 915:
                done["brief"] = True
                asyncio.create_task(self.brief())
            if not self.S.get("preflight") and 1005 <= hm < 1250 and self.lanes:
                self.S["preflight"] = True
                asyncio.create_task(asyncio.to_thread(self.preflight))
            if "news_call" not in self.S and not done.get("call") and 933 <= hm < 935 and self.lanes and self.desk.on:
                done["call"] = True
                asyncio.create_task(self.news_call())
            # news watch: 12:57 and 13:57 (right before the trades) are always logged; the quarter-hours only when the call changes
            slot = "12:57" if 1257 <= hm < 1300 else "13:57" if 1357 <= hm < 1400 else f"{hm // 100}:{hm % 100:02d}" if 945 <= hm <= 1530 and hm % 100 in (0, 15, 30, 45) else None
            if slot and done.get("slot") != slot and self.lanes and self.desk.on and self.today not in rules.FOMC and not getattr(self, "half_day", False):
                done["slot"] = slot
                asyncio.create_task(self.precheck(slot, loud=slot in ("12:57", "13:57")))
            try:
                self.track_settle()
                if any(not t.get("booked") for t in self.today_trades()):
                    self.settle()
                self.mark()
            except requests.RequestException as e:
                self.event(f"broker call failed {e!r}"[:160])
            self.save()
            busy = any(not t.get("booked") for t in self.today_trades())
            if hm >= 1600 and not busy or hm >= 1606:
                await self.review()
                self.event("session done")
                self.save()
                return
            await asyncio.sleep(1)
        self.event("job time limit reached; state saved for the next job")
        self.save()


async def amain(a):
    H = feed.load_keys(os.path.expanduser(a.env) if a.env else None)
    c = feed.clock(H)
    nxt = datetime.fromisoformat(c["next_open"]).astimezone(ET)
    if not c["is_open"] and nxt.date() != now_et().date():
        print("no session today; next open", c["next_open"])
        return
    deadline = time.time() + a.max_minutes * 60
    while not c["is_open"] and (nxt - now_et()).total_seconds() > 20 * 60:
        await asyncio.sleep(30)
    os.makedirs(LIVE, exist_ok=True)
    e = Edge(H, dry=a.dry)
    if c["is_open"]:
        e.catch_up()
    tasks = [asyncio.create_task(x) for x in (e.stock_stream(), e.option_stream(), e.news_stream())]
    await e.housekeeping(deadline)
    for t in tasks:
        t.cancel()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--env", default=None)
    p.add_argument("--max-minutes", type=float, default=400)
    p.add_argument("--dry", action="store_true", help="no orders (fills = quotes)")
    asyncio.run(amain(p.parse_args()))


if __name__ == "__main__":
    main()
