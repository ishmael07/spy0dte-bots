"""Config loading + hashing. The config is frozen into the run manifest (full text + sha256)."""
import copy
import hashlib
import json
import os

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TIERS = ("verified quote replay", "quote snapshot approximation", "trade-only exploratory", "synthetic fixture")


def load(path):
    with open(path) as f:
        text = f.read()
    cfg = yaml.safe_load(text)
    cfg["_path"] = os.path.relpath(os.path.abspath(path), ROOT)
    cfg["_text"] = text
    cfg["_hash"] = hashlib.sha256(text.encode()).hexdigest()
    return cfg


def public(cfg):
    """Config without private underscore keys (what goes into manifest.json)."""
    return {k: copy.deepcopy(v) for k, v in cfg.items() if not k.startswith("_")}


def variants(cfg):
    return [v for vs in cfg["crowd"]["families"].values() for v in vs]


def stable_hash(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def resolve(path):
    return path if os.path.isabs(path) else os.path.join(ROOT, path)
