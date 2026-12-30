import copy
import json
from pathlib import Path

import pytest
import yaml

from gauge_contract import KINDS, check, check_directory, schema
from gauge_contract.__main__ import main

ROOT = Path(__file__).resolve().parents[1]
VALID = {
    kind: json.loads((ROOT / "examples" / "valid" / f"{kind}.json").read_text())
    for kind in KINDS
}
DELETE = object()


def changed(kind, path, value):
    document = copy.deepcopy(VALID[kind])
    *parents, last = path
    target = document
    for key in parents:
        target = target[key]
    if value is DELETE:
        del target[last]
    else:
        target[last] = value
    return document


@pytest.mark.parametrize("kind", KINDS)
def test_the_examples_keep_the_contract(kind):
    assert check(kind, VALID[kind]) == []


OK, UNKNOWN = ("metrics", 0), ("metrics", 2)
RANGE, NO_RANGE = ("estimates", 0), ("estimates", 1)


@pytest.mark.parametrize(
    ("kind", "path", "value"),
    [
        # A missing value is never a number, and a number is never unexplained.
        ("pool_metrics", (*OK, "value"), DELETE),
        ("pool_metrics", (*OK, "unit"), DELETE),
        ("pool_metrics", (*OK, "reason"), "pool_drained"),
        ("pool_metrics", (*UNKNOWN, "reason"), DELETE),
        ("pool_metrics", (*UNKNOWN, "value"), "0"),
        ("pool_metrics", (*UNKNOWN, "reason"), "no idea"),
        # Decimals are exact text.
        ("pool_metrics", (*OK, "value"), 0),
        ("pool_metrics", (*OK, "value"), "1e-7"),
        ("pool_metrics", (*OK, "value"), "-0.0"),
        ("pool_metrics", (*OK, "value"), "NaN"),
        ("pool_metrics", (*OK, "value"), ""),
        ("pools", ("items", 0, "reserve_a"), "-1"),
        ("pools", ("items", 0, "reserve_a"), "1.00000001"),
        ("pools", ("items", 0, "reserve_a"), DELETE),
        # A calculation cannot pass for an estimate, or the reverse.
        ("pool_metrics", (*OK, "layer"), 3),
        ("estimates", (*RANGE, "layer"), 2),
        # Values their definitions rule out.
        ("pool_metrics", ("metrics", 1, "value"), "0.01"),
        ("pool_metrics", (*OK, "value"), "-1.01"),
        # An estimate is a range with evidence, or a reason.
        ("estimates", (*RANGE, "upper"), DELETE),
        ("estimates", (*RANGE, "lower"), "0.5"),
        ("estimates", (*RANGE, "lower"), "-1.5"),
        ("estimates", (*NO_RANGE, "lower"), "0"),
        ("estimates", (*NO_RANGE, "reason"), DELETE),
        ("estimates", ("backtest",), None),
        ("estimates", ("backtest",), DELETE),
        ("estimates", ("backtest", "observed_coverage"), "1.2"),
        ("estimates", ("backtest", "standard_error"), "-0.1"),
        ("estimates", ("stated_coverage",), "90"),
        # Documents agree with themselves.
        ("pool_metrics", (*OK, "since", "at"), "2026-01-08T00:00:00+00:00"),
        ("pool_metrics", ("snapshot", "ledger_low"), 201),
        ("snapshots", (0, "taken_at"), "yesterday"),
        ("snapshots", (0, "extra"), 1),
        ("pools", ("items", 0, "asset_b"), "native"),
    ],
)
def test_a_broken_document_is_caught(kind, path, value):
    assert check(kind, changed(kind, path, value)) != []


@pytest.mark.parametrize(
    ("kind", "path"),
    [("pools", ("items",)), ("pool_metrics", ("metrics",)), ("estimates", RANGE[:1])],
)
def test_a_repeated_entry_is_caught(kind, path):
    document = copy.deepcopy(VALID[kind])
    entries = document[path[0]]
    entries.append(copy.deepcopy(entries[0]))
    assert any("appears 2 times" in problem for problem in check(kind, document))


def test_the_same_metric_may_cover_two_windows():
    document = copy.deepcopy(VALID["pool_metrics"])
    other = copy.deepcopy(document["metrics"][0])
    other["since"]["at"] = "2025-12-25T00:00:00Z"
    document["metrics"].append(other)
    assert check("pool_metrics", document) == []


def test_snapshots_are_newest_first():
    older = {**VALID["snapshots"][0], "id": "old", "taken_at": "2026-01-01T00:00:00Z"}
    assert check("snapshots", [*VALID["snapshots"], older]) == []
    assert check("snapshots", [older, *VALID["snapshots"]]) != []


@pytest.fixture
def export(tmp_path):
    def write(name, document):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document))

    write("snapshots.json", VALID["snapshots"])
    write("pools.json", VALID["pools"])
    for pool in VALID["pools"]["items"]:
        write(
            f"pools/{pool['id']}/metrics.json",
            {**VALID["pool_metrics"], "pool_id": pool["id"]},
        )
    return tmp_path, write


def test_an_export_that_agrees_with_itself(export, capsys):
    directory, _ = export
    assert check_directory(directory) == []
    assert main([str(directory)]) == 0
    assert capsys.readouterr().out == "keeps the contract\n"


@pytest.mark.parametrize("damage", ["missing", "unlisted", "mislabelled", "snapshot"])
def test_an_export_that_does_not(export, damage, capsys):
    directory, write = export
    first, second = (pool["id"] for pool in VALID["pools"]["items"])
    if damage == "missing":
        (directory / "pools" / first / "metrics.json").unlink()
    elif damage == "unlisted":
        write("pools.json", {"items": VALID["pools"]["items"][:1]})
    elif damage == "mislabelled":
        write(
            f"pools/{first}/metrics.json", {**VALID["pool_metrics"], "pool_id": second}
        )
    else:
        write("snapshots.json", [{**VALID["snapshots"][0], "ledger_high": 999}])
    assert check_directory(directory) != []
    assert main([str(directory)]) == 1
    assert "breaks the contract" in capsys.readouterr().out


def test_an_unreadable_export_is_a_problem_not_a_pass(tmp_path):
    assert check_directory(tmp_path) != []
    (tmp_path / "snapshots.json").write_text("{")
    assert any("snapshots.json" in problem for problem in check_directory(tmp_path))


def test_the_command_refuses_what_it_does_not_understand(tmp_path, capsys):
    assert main([]) == 2
    assert main(["pool", "x.json"]) == 2
    assert main(["pools", str(tmp_path / "absent.json")]) == 2
    capsys.readouterr()


def test_the_schema_and_the_cores_api_describe_the_same_thing():
    """core/openapi.yaml is the core's own file, copied. Whichever side changes
    alone fails here."""
    api = yaml.safe_load((ROOT / "core" / "openapi.yaml").read_text())
    theirs = api["components"]["schemas"]
    ours = schema()["$defs"]
    pairs = {"Pool": "pool", "SnapshotMeta": "snapshot", "MetricValue": "metric"}
    for their_name, our_name in pairs.items():
        them, us = theirs[their_name], ours[our_name]
        assert set(them["properties"]) == set(us["properties"]), our_name
        assert set(them["required"]) == set(us["required"]), our_name
    for field in ("metric", "layer", "status"):
        us = ours["metric"]["properties"][field]
        them = theirs["MetricValue"]["properties"][field]["enum"]
        assert us.get("enum", [us.get("const")]) == them, field
    assert (
        ours["metric"]["properties"]["reason"]["enum"] == theirs["ReasonCode"]["enum"]
    )
