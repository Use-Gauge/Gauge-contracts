# gauge-contracts

The data contract between Gauge's repositories, and a checker for it.

**Status: pre-alpha, version 0. It can still change.**

**This is not a smart contract.** Gauge computes everything from public ledger data, so
putting the results on-chain would add cost without adding anything a reader cannot
recompute. The core explains
[what would change that](https://github.com/Use-Gauge/Gauge-core/blob/main/docs/handoff/gauge-contracts-note.md).

[Gauge](https://github.com/Use-Gauge/Gauge-core) measures what a Stellar liquidity-pool
position earned or lost compared with just holding the assets. Three repositories pass that
data around:

| Repository | Writes | Reads |
|---|---|---|
| [gauge-core](https://github.com/Use-Gauge/Gauge-core) | pools, snapshots, metrics | |
| [gauge-ai](https://github.com/Use-Gauge/Gauge-ai) | estimates | pool states from the core |
| [gauge-frontend](https://github.com/Use-Gauge/Gauge-frontend) | | everything above |

## What it enforces

- **A missing value has a reason.** Every figure is either a value or the reason there is
  none. It cannot be both or neither, and "unknown" can never be sent as 0.
- **Numbers are exact text.** A decimal arrives as `"0.0571909"`, so no program rounds it by
  accident.
- **Calculations and estimates cannot be confused.** A calculated metric is marked layer 2, an
  estimate layer 3. An estimate is always a range, and must come with how past ranges did.
- **Impossible values are refused**, such as an impermanent loss above zero.
- **Files agree with each other.** Every listed pool has its metrics, from a known snapshot.

It checks that data is well formed. It cannot tell whether a figure is *right*. The core's
own tests do that.

## Use it

The rules for a single document are in [`schema/gauge-v0.json`](schema/gauge-v0.json), which
any JSON Schema library can read. The checker adds the rules a schema cannot express:

```sh
uv sync
uv run gauge-contract path/to/export          # a directory the core exported
uv run gauge-contract estimates path/to.json  # one document
```

[`examples/valid/`](examples/valid) has one of each document. Their figures are invented.

## Changing it

[`core/openapi.yaml`](core/openapi.yaml) is a copy of the core's API description. A test fails
if it and the schema name different fields or reasons, so a change has to be made on both
sides.

```sh
uv run ruff check . && uv run pytest
```

Apache-2.0. See [LICENSE](LICENSE).
