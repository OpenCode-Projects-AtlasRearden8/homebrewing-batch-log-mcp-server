# Status

## What was built

A local-first Python stdio MCP server for homebrew batch notes. It covers the requested scope:

- MCP tools to create batches, add ingredients, log yeast, add gravity readings, log bottling dates, list and fetch batches, change batch status, calculate ABV, check for stalled fermentation, and export JSON.
- Plain local JSON files, one per batch, under a configurable data directory. No database, no network code, no accounts, no telemetry.
- Automatic ABV, apparent attenuation, and stall analysis based on the two latest gravity readings.
- JSON Schema 2020-12 contract at `schema/batch.schema.json`.
- Unit, schema, server, stdio-loop, and subprocess integration tests.
- README with copy-paste usage commands, MIT LICENSE with the required Asdale Dynamics, LLC copyright line, and an Asdale Dynamics, LLC credit in the README.

## How to run

From this folder:

```bash
python3 -m homebrew_batch_log_mcp --data-dir ./data
```

Or install the console script:

```bash
python3 -m pip install -e .
homebrew-batch-log-mcp --data-dir ./data
```

The server speaks newline-delimited JSON-RPC over stdio and is normally started by an MCP client. The README contains a client configuration block and a terminal smoke-test command.

## Verification

- `python3 -m pytest -q` -> 42 passed.
- `python3 -m compileall -q homebrew_batch_log_mcp tests` -> success.
- `python3 -m pip wheel . --no-deps --no-build-isolation` -> wheel built successfully.
- Manual stdio smoke test with `initialize` and `tools/list` -> valid JSON-RPC responses, exit code 0.
- Integration test spawns the real server twice against a temporary data directory, exercises the full logging lifecycle, checks the on-disk plain JSON files, and verifies the JSON export.
- Schema tests validate a real stored batch with `jsonschema` using the JSON Schema file.

## Known gaps

- Writes are atomic per file but there is no cross-process locking. Run one server process per data directory.
- ABV uses the homebrew approximation `(OG - FG) * 131.25`; it is not a lab-grade measurement.
- Stall detection only compares the two most recent gravity readings and does not know about recipe style, temperature history, or yeast attenuation ranges.
- No recipe formulation, water chemistry, packaging carbonation calculation, or graphical interface.
- The package targets Python 3.9 and newer; tests were run on Python 3.13.
