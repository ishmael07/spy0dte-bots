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
         ("CNBC", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114"))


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
