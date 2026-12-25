"""Check documents against the Gauge data contract.

The schema covers the shape of one document. This module adds what a schema
cannot say: bounds on decimals written as text, and agreement between documents.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterator
from decimal import Decimal
from functools import cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

KINDS = ("pools", "snapshots", "pool_metrics", "estimates")

# Bounds from gauge-core's docs/metrics.md. None is unbounded.
BOUNDS: dict[str, tuple[int | None, int | None]] = {
    "il": (-1, 0),
    "fee_yield": (-1, None),
    "net_pnl": (-1, None),
    "hhi": (0, 1),
    "top_holder_share": (0, 1),
    "max_drawdown": (-1, 0),
    "realised_vol": (0, None),
}


@cache
def schema() -> dict[str, Any]:
    here = Path(__file__).parent
    installed = here / "gauge-v0.json"
    source = here.parents[1] / "schema" / "gauge-v0.json"
    return json.loads((installed if installed.is_file() else source).read_text())


def check(kind: str, document: Any) -> list[str]:
    """Every way ``document`` breaks the contract. Empty means it does not."""
    if kind not in KINDS:
        raise ValueError(f"{kind!r} is not one of {', '.join(KINDS)}")
    validator = Draft202012Validator({**schema(), "$ref": f"#/$defs/{kind}"})
    problems = [
        f"{error.json_path}: {error.message}"
        for error in validator.iter_errors(document)
    ]
    # The rules below read fields the schema has just vouched for.
    return problems or list(_RULES[kind](document))


def _pools(document: dict[str, Any]) -> Iterator[str]:
    yield from _repeated("pool", (pool["id"] for pool in document["items"]))
    for pool in document["items"]:
        if pool["asset_a"] == pool["asset_b"]:
            yield f"{pool['id']}: both assets are {pool['asset_a']}"


def _snapshots(document: list[dict[str, Any]]) -> Iterator[str]:
    yield from _repeated("snapshot", (s["id"] for s in document))
    times = [s["taken_at"][:19] for s in document]
    if times != sorted(times, reverse=True):
        yield "snapshots are not newest first"
    for snapshot in document:
        yield from _snapshot(snapshot)


def _snapshot(s: dict[str, Any]) -> Iterator[str]:
    if s.get("ledger_low", 0) > s.get("ledger_high", float("inf")):
        yield f"snapshot {s['id']}: ledger_low is after ledger_high"


def _pool_metrics(document: dict[str, Any]) -> Iterator[str]:
    snapshot = document["snapshot"]
    yield from _snapshot(snapshot)
    yield from _repeated(
        "metric",
        (
            f"{m['metric']} since {m['since']['at'] if 'since' in m else 'ever'}"
            for m in document["metrics"]
        ),
    )
    for m in document["metrics"]:
        if "since" in m and m["since"]["at"][:19] >= snapshot["taken_at"][:19]:
            yield f"{m['metric']}: its window begins after the snapshot"
        if m["status"] == "OK":
            low, high = BOUNDS[m["metric"]]
            value = Decimal(m["value"])
            if (low is not None and value < low) or (high is not None and value > high):
                yield f"{m['metric']}: {value} is outside {low} to {high}"


def _estimates(document: dict[str, Any]) -> Iterator[str]:
    stated = Decimal(document["stated_coverage"])
    if not 0 < stated < 1:
        yield f"stated_coverage is {stated}, not between 0 and 1"
    backtest = document["backtest"]
    if backtest is not None:
        if not 0 <= Decimal(backtest["observed_coverage"]) <= 1:
            yield "observed_coverage is not between 0 and 1"
        if Decimal(backtest["standard_error"]) < 0:
            yield "standard_error is negative"
    yield from _repeated(
        "estimate",
        (
            f"{e['pool_id']} from {e['from']['at']} for {e['horizon_days']} days"
            for e in document["estimates"]
        ),
    )
    for e in document["estimates"]:
        if e["status"] != "OK":
            continue
        if backtest is None:
            yield f"{e['pool_id']}: a range without a backtest"
        if Decimal(e["lower"]) > Decimal(e["upper"]):
            yield f"{e['pool_id']}: lower is above upper"
        if Decimal(e["lower"]) < -1:
            yield f"{e['pool_id']}: a loss of more than everything"


def _repeated(what: str, keys: Iterator[str]) -> Iterator[str]:
    for key, count in Counter(keys).items():
        if count > 1:
            yield f"{what} appears {count} times: {key}"


_RULES = {
    "pools": _pools,
    "snapshots": _snapshots,
    "pool_metrics": _pool_metrics,
    "estimates": _estimates,
}


def check_directory(directory: Path) -> list[str]:
    """Check an export: files laid out at the paths the read API serves."""
    problems: list[str] = []

    def read(kind: str, name: str) -> Any:
        """The document, or None after recording why it cannot be used."""
        try:
            document = json.loads((directory / name).read_text())
        except (OSError, ValueError) as error:
            problems.append(f"{name}: {error}")
            return None
        found = check(kind, document)
        problems.extend(f"{name}: {problem}" for problem in found)
        return None if found else document

    snapshots = read("snapshots", "snapshots.json")
    pools = read("pools", "pools.json")
    if snapshots is None or pools is None:
        return problems
    listed = {pool["id"] for pool in pools["items"]}
    present = {path.parent.name for path in directory.glob("pools/*/metrics.json")}
    problems += [f"pool {i} has no metrics file" for i in sorted(listed - present)]
    problems += [f"pool {i} is not in pools.json" for i in sorted(present - listed)]
    for pool_id in sorted(listed & present):
        name = f"pools/{pool_id}/metrics.json"
        document = read("pool_metrics", name)
        if document is None:
            continue
        if document["pool_id"] != pool_id:
            problems.append(f"{name}: describes pool {document['pool_id']}")
        if document["snapshot"] not in snapshots:
            problems.append(f"{name}: its snapshot is not in snapshots.json")
    return problems
