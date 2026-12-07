"""One process, one set of Alpaca streams, several engines.

Alpaca allows a single websocket per stream per API key (a second one gets error 406), so Apex and Edge cannot
each open their own. The hub owns the three streams (stock ticks/bars, option quotes, news) using Apex's stream
code, and hands every message to each engine. An error inside one engine is logged and never reaches the other.

  python3 edge/hub.py --env ~/dawn-raid/.env [--max-minutes 336] [--dry] [--only edge|apex]
"""
import argparse
import asyncio
import os
import sys
import time
import traceback
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from alpaca import feed  # noqa: E402
from apex.stream import Apex, ET, LIVE, now_et  # noqa: E402
from edge.engine import Edge  # noqa: E402


class Hub(Apex):
    """Borrows Apex.stock_stream / option_stream / news_stream; everything they call fans out to the engines."""

    class _Desk:
        on = True

    def __init__(self, H, engines):
        self.H, self.engines = H, engines
        self.desk = self._Desk()
        self.quotes = {}
        self.opt_ws = None
        self.opt_subs = set()
        self._tick = None
        for e in engines:
            e.quotes = self.quotes                    # one shared quote cache

    def _each(self, what, fn):
        for e in self.engines:
            try:
                fn(e)
            except Exception:
                print(now_et().strftime("%H:%M:%S"), f"[hub] {type(e).__name__}.{what} failed:\n{traceback.format_exc()[-1500:]}", flush=True)

    def event(self, msg, **kw):
        print(now_et().strftime("%H:%M:%S"), "[hub]", msg, flush=True)

    @property
    def tick(self):
        return self._tick

    @tick.setter
    def tick(self, p):
        self._tick = p
        for e in self.engines:
            e.tick = p

    def fast_check(self):
        self._each("fast_check", lambda e: e.fast_check())

    def feed_bar(self, i, b):
        self._each("feed_bar", lambda e: e.feed_bar(i, dict(b)))

    def sub_options(self):
        def one(e):
            e.opt_ws, e.opt_subs = self.opt_ws, self.opt_subs      # shared socket and shared subscription set
            e.sub_options()
        self._each("sub_options", one)

    async def on_news(self, n):
        for e in self.engines:
            try:
                await e.on_news(dict(n))
            except Exception:
                print(now_et().strftime("%H:%M:%S"), f"[hub] {type(e).__name__}.on_news failed:\n{traceback.format_exc()[-800:]}", flush=True)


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
    engines = []
    for name, cls in (("apex", Apex), ("edge", Edge)):
        if a.only in (None, name):
            try:
                engines.append(cls(H, dry=a.dry))
            except Exception:
                print(f"[hub] could not start {name}:\n{traceback.format_exc()[-1500:]}", flush=True)
    hub = Hub(H, engines)
    if c["is_open"]:
        hub._each("catch_up", lambda e: e.catch_up())
    tasks = [asyncio.create_task(x) for x in (hub.stock_stream(), hub.option_stream(), hub.news_stream())]

    async def keep(e):
        try:
            await e.housekeeping(deadline)
        except Exception:
            print(f"[hub] {type(e).__name__}.housekeeping stopped:\n{traceback.format_exc()[-1500:]}", flush=True)
            try:
                e.dirty = True
                e.save()
            except Exception:
                pass

    await asyncio.gather(*(keep(e) for e in engines))
    for t in tasks:
        t.cancel()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--env", default=None)
    p.add_argument("--max-minutes", type=float, default=400)
    p.add_argument("--dry", action="store_true", help="no orders (fills = quotes)")
    p.add_argument("--only", choices=("apex", "edge"), default=None)
    asyncio.run(amain(p.parse_args()))


if __name__ == "__main__":
    main()
