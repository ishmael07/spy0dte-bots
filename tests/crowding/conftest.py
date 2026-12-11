import copy
import os
import socket
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from research.crowding import config  # noqa: E402


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Every crowding test must run offline: any socket connection fails the test."""
    def guard(*a, **k):
        raise RuntimeError("network access attempted in an offline test")
    monkeypatch.setattr(socket.socket, "connect", guard)


@pytest.fixture
def cfg():
    return config.load(os.path.join(ROOT, "configs", "crowding.yml"))


@pytest.fixture
def small_fixture_cfg():
    c = config.load(os.path.join(ROOT, "configs", "crowding_fixture.yml"))
    c = copy.deepcopy(c)
    c["data"]["fixture"] = dict(seed=11, start="2025-06-23", sessions=10)   # spans the 2025-07-03 half-day + 07-04 holiday
    c["evaluation"]["bootstrap_reps"] = 200
    c["evaluation"]["placebo_reps"] = 2
    c["evaluation"]["gates"]["min_quote_sessions"] = 30
    return c
