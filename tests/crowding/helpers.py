import numpy as np
import pandas as pd

from research.crowding import data
from research.crowding.calendar import Calendar

CAL = Calendar()


def quotes(rows, session="2026-12-10"):
    """rows: (right, strike, obs_ts str/Timestamp, bid, ask[, expiry][, quote_ts][, ask_size])"""
    recs = []
    for r in rows:
        right, k, t, bid, ask = r[:5]
        exp = r[5] if len(r) > 5 and r[5] else session
        qts = pd.Timestamp(r[6]) if len(r) > 6 and r[6] else pd.NaT
        asz = r[7] if len(r) > 7 else np.nan
        recs.append(dict(session=session, option_id=data.option_id(exp, right, k), underlying="SPY", expiry=exp, strike=float(k),
                         right=right, multiplier=100, bid=bid, ask=ask, bid_size=np.nan, ask_size=asz,
                         quote_ts=qts, obs_ts=pd.Timestamp(t), vendor="test", feed="test", ts_convention="test"))
    q = pd.DataFrame(recs)
    q["quote_ts"] = pd.to_datetime(q["quote_ts"], utc=True)
    q["obs_ts"] = pd.to_datetime(q["obs_ts"], utc=True)
    return q


def classified(q, cfg):
    return data.classify_quotes(q, cfg, CAL)


def events(rows, session="2026-12-10"):
    """rows: (event_id, decision_ts, spot, direction)"""
    return pd.DataFrame([dict(event_id=e, session=session, decision_ts=pd.Timestamp(t), spot=s, direction=d) for e, t, s, d in rows])
