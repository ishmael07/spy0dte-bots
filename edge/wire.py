"""Market-level headlines for Edge's AI desk. Alpaca's news stream is company press releases; it carries almost
nothing about the index (on 2026-12-07 it had no headline explaining a -1% day). These public RSS feeds do.
Headlines are untrusted text: they only ever reach the AI prompts as data, like the Alpaca ones."""
import xml.etree.ElementTree as XT
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

import requests

ET = ZoneInfo("America/New_York")
FEEDS = (("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_bulletins"),
         ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
         ("CNBC", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114"),
         ("CNBC Tech", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=19854910"),
         ("CNBC Economy", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=20910258"))
# the ten largest SPY holdings: about a third of the index, so their moves explain most index days
BIG = ("NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "META", "AVGO", "TSLA", "BRK.B", "JPM")


def movers(H):
    """one headline-shaped line with today's move in the biggest SPY stocks (live IEX prices vs yesterday's close); [] on failure"""
    try:
        r = requests.get("https://data.alpaca.markets/v2/stocks/snapshots", headers=H, params=dict(symbols=",".join(BIG), feed="iex"), timeout=10)
        mv = []
        for s, x in r.json().items():
            p0 = (x.get("prevDailyBar") or {}).get("c")
            p1 = (x.get("latestTrade") or {}).get("p") or (x.get("dailyBar") or {}).get("c")
            if p0 and p1:
                mv.append((100 * (p1 / p0 - 1), s))
        if not mv:
            return []
        mv.sort(key=lambda m: -abs(m[0]))
        up = sum(1 for m, _ in mv if m > 0)
        now = datetime.now(timezone.utc)
        return [dict(et=now.astimezone(ET).strftime("%m-%d %H:%M"), ts=now.timestamp(),
                     headline=f"[Big stocks now] {up} of {len(mv)} up; " + ", ".join(f"{s} {m:+.1f}%" for m, s in mv))]
    except Exception:
        return []


def market(hours=18, limit=40):
    """[{et, headline, ts}] newest last, from the last `hours` hours; [] if every feed fails"""
    cut, seen, out = datetime.now(timezone.utc) - timedelta(hours=hours), set(), []
    for src, url in FEEDS:
        try:
            r = requests.get(url, timeout=10, headers={"User-Agent": "Mozilla/5.0 (rss reader)"})
            for it in XT.fromstring(r.content).iter("item"):
                title = " ".join((it.findtext("title") or "").split())
                try:
                    t = parsedate_to_datetime(it.findtext("pubDate") or "")
                except (TypeError, ValueError):
                    continue
                if t.tzinfo is None:
                    t = t.replace(tzinfo=timezone.utc)
                if not title or title.lower() in seen or not cut <= t <= datetime.now(timezone.utc) + timedelta(minutes=5):
                    continue
                seen.add(title.lower())
                out.append(dict(et=t.astimezone(ET).strftime("%m-%d %H:%M"), headline=f"[{src}] {title}"[:240], ts=t.timestamp()))
        except Exception:
            continue
    return sorted(out, key=lambda h: h["ts"])[-limit:]


if __name__ == "__main__":
    for h in market():
        print(h["et"], h["headline"])
