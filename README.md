# Homebrew Batch Log MCP Server

A local-first [Model Context Protocol](https://modelcontextprotocol.io/) server for homebrewers whose batch notes live in messy paper notebooks. Log batches, ingredients, yeast, gravity readings, and bottling dates in plain English through any MCP-capable assistant. Everything is stored as plain JSON files on your own computer. No account, no cloud, no network calls.

Built and maintained by **Asdale Dynamics, LLC**.

## Why this exists

A typical notebook page says "5 gal IPA, 1.052 OG, pitched US-05 on 11/1" and three weeks later you cannot tell whether the gravity stopped at 1.018 or was still moving. This server keeps the same notes, but structured enough to compute ABV, watch the gravity trend, and warn you when a fermentation looks stalled before you bottle.

## Features

- Log batches, ingredients, yeast pitches, gravity readings, and bottling details.
- Compute ABV and apparent attenuation automatically from original and final gravity.
- Flag stalled fermentation by comparing the two latest gravity readings.
- Keep one readable JSON file per batch under a local data directory.
- Export every batch to a single JSON backup file.
- Use only the Python standard library at runtime.
- Run over local stdio; nothing is sent over a network.

## Requirements

- Python 3.9 or newer.
- An MCP-capable client (Claude Desktop, a local MCP client, or the manual JSON-RPC commands below).

## Installation

Run it directly from this folder without installing anything:

```bash
python3 -m homebrew_batch_log_mcp --data-dir ./data
```

Or install the console command in editable mode:

```bash
python3 -m pip install -e .
homebrew-batch-log-mcp --data-dir ./data
```

For the test suite:

```bash
python3 -m pip install -e ".[test]"
python3 -m pytest -q
```

## Usage

Start the server from the repository root with a local data directory:

```bash
python3 -m homebrew_batch_log_mcp --data-dir ./data
```

The server speaks newline-delimited JSON-RPC over stdio, so it normally waits for an MCP client. Add it to your MCP client configuration like this (use an absolute path for the data directory):

```json
{
  "mcpServers": {
    "homebrew-batch-log": {
      "command": "python3",
      "args": [
        "-m",
        "homebrew_batch_log_mcp",
        "--data-dir",
        "/absolute/path/to/homebrew-data"
      ]
    }
  }
}
```

If you installed the console script, the command can be `homebrew-batch-log-mcp` with `args` set to only the data directory arguments.

Smoke-test the protocol from a terminal without a client:

```bash
printf '%s\n' \
  '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"terminal","version":"1.0"}}}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' \
  | python3 -m homebrew_batch_log_mcp --data-dir ./data
```

You should see one JSON response for `initialize` and one list of tools.

Then ask your assistant things like:

- "Start a batch called Autumn IPA, brewed 2026-11-01, 5 gallons, American IPA."
- "Add 10 lb Maris Otter as a grain, mashed."
- "Log US-05 yeast from Fermentis, 11.5 grams, pitched on brew day."
- "Add a gravity reading of 1.052 on 2026-11-01 and 1.052 on 2026-11-09."
- "Check whether this fermentation is stalled."
- "Bottle it on 2026-11-20 at 1.010 with 120 grams of priming sugar, 24 bottles."
- "Export all of my batches to JSON."

### Tools

| Tool | What it does |
| --- | --- |
| `create_batch` | Create a batch with a name, brew date, size, style, and notes. |
| `add_ingredient` | Add a grain, extract, hop, yeast, adjunct, fining, or water treatment. |
| `log_yeast` | Record strain, lab, form, pitch amount, and pitch date. |
| `add_gravity_reading` | Log a specific gravity reading with date, temperature, and notes. |
| `log_bottling` | Record bottling date, final gravity, priming sugar, bottle count, and mark the batch bottled. |
| `get_batch` | Return the full batch plus ABV, attenuation, and fermentation analysis. |
| `list_batches` | List batches, newest brew date first, with ABV and stall status. |
| `calculate_abv` | Calculate ABV and attenuation without saving anything. |
| `check_fermentation` | Compare the two latest gravity readings and flag a stall. |
| `set_batch_status` | Mark a batch active, bottled, or archived. |
| `export_json` | Write all batches to one JSON file. |

### Where your data lives

The server writes plain JSON files, one per batch:

```text
data/
  batches/
    b-1a2b3c4d5e.json
  exports/
    homebrew-export-20261204T193500Z.json
```

You can open, copy, back up, or delete those files with any text editor. Set `HOMEBREW_LOG_DIR` instead of `--data-dir` if you prefer an environment variable:

```bash
HOMEBREW_LOG_DIR=/absolute/path/to/homebrew-data python3 -m homebrew_batch_log_mcp
```

### ABV and stall detection

ABV uses the standard homebrew approximation:

```text
ABV = (original gravity - final gravity) * 131.25
```

Apparent attenuation is `(OG - FG) / (OG - 1) * 100`.

A fermentation is flagged as stalled when the two latest gravity readings are at least 7 days apart and the gravity dropped by less than 0.002. Both thresholds can be changed per `check_fermentation` call with `stall_days` and `min_drop`. Once a batch is bottled, stall checks report `complete` instead.

## Schema

The stored batch format is documented in [`schema/batch.schema.json`](schema/batch.schema.json) using JSON Schema 2020-12. The schema test suite validates real batches written by the store against that file.

## Tests

The tests cover brewing math, stall detection, storage, schema validation, the MCP request handler, the stdio loop, and a full subprocess integration session:

```bash
python3 -m pytest -q
```

Tests run offline and use temporary directories. No network, credentials, or personal data are required.

## Privacy

This server has no network code, no telemetry, and no accounts. It only reads and writes the local data directory you choose.

## License

MIT. See [LICENSE](LICENSE).

Copyright (c) 2026 Asdale Dynamics, LLC.
