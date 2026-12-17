"""Offline checks for replay, forward fills, clock boundaries and publication."""

import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from alpaca import feed
from pulse import live
from pulse.core import advance, finish, start, valid
from pulse.replay import ROOT, read, run, sessions

DAY = "2026-12-16"


def bars():
    return {i: (700, 701, 700, 701, 400) for i in range(1, 100)}


class Tests(unittest.TestCase):
    def test_cash_delay_and_stop(self):
        s = start(DAY, 500)
        q = {"C701": [1, 1.01], "C702": [0.83, 0.84]}
        advance(s, 15, bars(), q)
        self.assertEqual((s["symbol"], s["stage"]), ("C702", "Queued"))
        advance(s, 15, bars(), q)
        self.assertNotIn("entry", s)
        advance(s, 16, bars(), q)
        self.assertEqual(s["cash"], 413.35)
        advance(s, 17, bars(), {"C702": [0.31, 0.32]})
        self.assertEqual(s["stage"], "Open")
        advance(s, 18, bars(), {"C702": [0.29, 0.30]})
        self.assertEqual(s["pnl"], -60.3)
        self.assertEqual(s["cash"], 439.7)
        advance(s, 22, bars(), q)
        self.assertEqual(s["signals"], 1)

    def test_risk_and_stale_intent(self):
        s = start(DAY, 500)
        q = {"C701": [0.94, 0.95]}
        advance(s, 15, bars(), q)
        advance(s, 16, bars(), q, alert="CPI")
        self.assertEqual(s["budget"], 50.0)
        self.assertNotIn("entry", s)
        advance(s, 18, bars(), q)
        advance(s, 25, bars(), q)
        self.assertNotIn("entry", s)
        self.assertEqual(s["sent"], 25)
        self.assertFalse(any(valid(q) for q in [[0, 0.5], [0.5, 0.5], [0.8, 0.4], [1, float("inf")], None]))
        self.assertTrue(valid([0.5, 0.5], True))

    def test_session_end(self):
        s = start(DAY, 500, 210)
        q = {"C701": [0.94, 0.95]}
        for i in (15, 16, 180):
            advance(s, i, bars(), q)
        self.assertEqual(s["sell"], "Time exit")
        finish(s)
        self.assertTrue(s["unresolved"])
        self.assertEqual(s["cash"], 402.35)
        finish(s)
        self.assertEqual(s["cash"], 402.35)

    def test_lookahead_and_news(self):
        headlines = {
            "day": DAY,
            "news": [{"et": "09:50", "headline": "CPI now"}, {"et": "09:35", "headline": "Earnings"}],
        }
        self.assertIsNone(live.news(DAY, 15, headlines)["reason"])
        self.assertTrue(live.news(DAY, 20, headlines)["reason"])
        self.assertIsNone(live.news(DAY, 81, headlines)["reason"])
        s = start(DAY, 500)
        future = bars()
        future[16] = (500, 1000, 1, 1000, 999999)
        t = start(DAY, 500)
        advance(s, 15, bars(), {"C701": [0.94, 0.95]})
        advance(t, 15, future, {"C701": [0.94, 0.95]})
        self.assertEqual(s, t)

    def test_policy(self):
        hist = [dict(reduced=dict(pnl=1), base=dict(pnl=0)) for _ in range(20)]
        self.assertEqual(live.learn(hist[:-1])["scale"], 1)
        self.assertEqual(live.learn(hist)["scale"], 0.5)
        hist[-1]["base"]["pnl"] = 12
        self.assertEqual(live.learn(hist)["scale"], 1)
        hist[1]["base"]["unresolved"] = True
        self.assertEqual(live.learn(hist)["n"], 19)

    def test_feed_and_publishing(self):
        now = datetime(2026, 12, 16, 14, 45, 2, tzinfo=timezone.utc)

        def opt(ts):
            return dict(latestQuote=dict(t=ts, bp=0.91, ap=0.93))

        snaps = {
            "SPY261216C00701000": opt("2026-12-16T14:45:00Z"),
            "SPY261216C00702000": opt("2026-12-16T14:39:00Z"),
            "SPY261216C00703000": opt("2026-12-16T14:45:59Z"),
            "SPY261217C00702000": opt("2026-12-16T14:45:00Z"),
        }
        obs = {}
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            feed, "_get", return_value={"snapshots": snaps}
        ), patch.object(feed, "datetime", wraps=datetime) as clock:
            clock.now.return_value = now
            saved = os.getcwd()
            try:
                os.chdir(tmp)
                Path("data/live").mkdir(parents=True)
                self.assertEqual(feed.record_quotes({}, DAY, 701, observation=obs), 4)
            finally:
                os.chdir(saved)
            self.assertEqual(obs["quotes"], {"C701": [0.91, 0.93]})
            tape = [
                dict(t=f"2026-12-16T14:{29+i}:00Z", o=o, h=h, l=l, c=c, v=v)
                for i, (o, h, l, c, v) in bars().items()
                if i <= 16
            ]
            with patch.object(live, "LIVE", Path(tmp)), patch.object(
                live, "STATE", Path(tmp) / "s.json"
            ), patch.object(live, "PUBLIC", Path(tmp) / "p.json"):
                for m in (45, 45, 46):
                    obs["time"] = f"2026-12-16T14:{m}:02Z"
                    live.poll(DAY, tape, obs, "2026-12-16T16:00:00-05:00")
                self.assertEqual(read(live.PUBLIC)["desk"]["daily"]["stage"], "Open")
                live.after_close(datetime.fromisoformat("2026-12-16T16:00:05-05:00"))
                self.assertEqual(read(live.PUBLIC)["count"], 1)
                self.assertFalse(read(live.PUBLIC)["active"])

    def test_forward_replay_parity(self):
        data = sessions()
        state = {"history": []}
        for day, tape, chain, end in data:
            for i in range(1, end + 1):
                live.tick(state, day, i, end, tape, chain.get(i, {}), {})
            state = json.loads(json.dumps(state))
        self.assertEqual(len(state["history"]), 48)
        for arm, key in [("range", "daily"), ("selective", "selective")]:
            expected = run(data, arm)
            self.assertEqual(expected[-1]["cash"], 1212.25 if arm == "range" else 1786.95)
            for s, r in zip(expected, state["history"]):
                if key == "selective" or r["day"] <= data[19][0]:
                    self.assertEqual(s["cash"], r[key]["cash"])
                if "cost" in s:
                    self.assertLessEqual(s["cost"], min(125, s["start"] * 0.2) + 0.005)
                    self.assertLess(s["signal"], s["at"])
                    self.assertLess(s["at"], s["exit"])
        self.assertEqual(state["history"][0]["daily"]["pnl"], expected[0]["pnl"])
        self.assertEqual(len(read(ROOT / "pulse/context.json")), 48)


if __name__ == "__main__":
    unittest.main()
