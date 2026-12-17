"""Read the original archived UTC minute keys. Never interpolate option markets."""

import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from pulse.core import risk, start, advance, finish, START, SLIP
from edge.rules import FOMC

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / "alpaca/runtime/data/live"
ET = ZoneInfo("America/New_York")


def read(file):
    return json.loads(file.read_text())


def load(day, prints=False):
    tape, chain = {}, {}
    for b in read(LIVE / f"spy_1m_{day}.json"):
        if b.get("interpolated"):
            continue
        t = datetime.fromisoformat(b["begins_at"].replace("Z", "+00:00")).astimezone(ET)
        m = t.hour * 60 + t.minute - 569
        if 1 <= m <= 390:
            tape[m] = tuple(float(b[x + "_price"]) for x in ("open", "high", "low", "close")) + (
                b["volume"],
            )
    off = int(datetime.fromisoformat(day).replace(tzinfo=ET).utcoffset().total_seconds() // 60)
    for key, obs in read(LIVE / f"quotes_{day}.json").items():
        for ts, q in obs.items():
            m = int(ts[:2]) * 60 + int(ts[3:]) + off - 569
            if 1 <= m <= 390 and (prints or q[0] != q[1]):
                chain.setdefault(m, {})[key] = q
    return day, tape, chain, 210 if day == "2026-11-27" else 390


def sessions(prints=False):
    return [
        load(p.stem[7:], prints)
        for p in sorted(LIVE.glob("quotes_*.json"))
        if "2026-10-09" <= p.stem[7:] <= "2026-12-16"
    ]


def run(data, arm="range", slip=SLIP, adaptive=False, horizon=15, prints=False, calendar=True):
    cash, rows = START, []
    for day, tape, chain, end in data:
        s = start(day, cash, end)
        scale = risk(rows) if adaptive else 1.0
        s["scale"] = scale
        for m in range(1, end):
            advance(
                s,
                m,
                tape,
                chain.get(m, {}),
                arm=arm,
                slip=slip,
                alert="Fed decision" if calendar and day in FOMC else None,
                scale=scale,
                horizon=horizon,
                prints=prints,
            )
        finish(s)
        rows.append(s)
        cash = s["cash"]
    return rows
