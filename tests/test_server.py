from __future__ import annotations

import io
import json

from homebrew_batch_log_mcp.server import HomebrewMCPServer, TOOLS, run_stdio
from homebrew_batch_log_mcp.store import BatchStore


def request(server: HomebrewMCPServer, method: str, params=None, request_id=1):
    message = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        message["params"] = params
    return server.dispatch(message)


def call_tool(server: HomebrewMCPServer, name: str, arguments=None):
    response = request(server, "tools/call", {"name": name, "arguments": arguments or {}})
    return response["result"]


def test_initialize_and_tools_list(store: BatchStore):
    server = HomebrewMCPServer(store)
    init = request(
        server,
        "initialize",
        {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}},
    )
    assert init["result"]["protocolVersion"] == "2025-06-18"
    assert init["result"]["capabilities"]["tools"] == {"listChanged": False}
    assert init["result"]["serverInfo"]["name"] == "homebrew-batch-log"

    listing = request(server, "tools/list")
    names = [tool["name"] for tool in listing["result"]["tools"]]
    assert names == [tool["name"] for tool in TOOLS]
    for expected in (
        "create_batch",
        "add_ingredient",
        "log_yeast",
        "add_gravity_reading",
        "log_bottling",
        "get_batch",
        "list_batches",
        "calculate_abv",
        "check_fermentation",
        "export_json",
    ):
        assert expected in names


def test_ping_and_notifications(store: BatchStore):
    server = HomebrewMCPServer(store)
    assert request(server, "ping")["result"] == {}
    assert server.dispatch({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert server.dispatch({"jsonrpc": "2.0", "method": "notifications/cancelled"}) is None


def test_unknown_method_and_bad_params(store: BatchStore):
    server = HomebrewMCPServer(store)
    unknown = request(server, "does/not/exist")
    assert unknown["error"]["code"] == -32601
    missing_params = request(server, "tools/call")
    assert missing_params["error"]["code"] == -32602
    bad_arguments = request(server, "tools/call", {"name": "create_batch", "arguments": []})
    assert bad_arguments["error"]["code"] == -32602


def test_create_and_get_batch_tools(store: BatchStore):
    server = HomebrewMCPServer(store)
    result = call_tool(
        server,
        "create_batch",
        {
            "name": "Autumn IPA",
            "brew_date": "2026-11-01",
            "batch_size": 5,
            "batch_size_unit": "gal",
            "style": "American IPA",
        },
    )
    assert result["isError"] is False
    batch_id = result["structuredContent"]["batch"]["id"]

    got = call_tool(server, "get_batch", {"batch_id": batch_id})
    assert got["isError"] is False
    assert got["structuredContent"]["batch"]["name"] == "Autumn IPA"
    assert got["structuredContent"]["analysis"]["abv_percent"] is None

    listed = call_tool(server, "list_batches")
    assert listed["structuredContent"]["count"] == 1
    assert listed["structuredContent"]["batches"][0]["id"] == batch_id


def test_gravity_and_stall_tools(store: BatchStore):
    server = HomebrewMCPServer(store)
    created = call_tool(server, "create_batch", {"name": "Stuck Saison", "brew_date": "2026-11-01", "batch_size": 19})
    batch_id = created["structuredContent"]["batch"]["id"]
    call_tool(server, "add_gravity_reading", {"batch_id": batch_id, "date": "2026-11-01", "specific_gravity": 1.052})
    call_tool(server, "add_gravity_reading", {"batch_id": batch_id, "date": "2026-11-09", "specific_gravity": 1.052})

    checked = call_tool(server, "check_fermentation", {"batch_id": batch_id})
    assert checked["isError"] is False
    assert checked["structuredContent"]["stalled"] is True
    assert checked["structuredContent"]["status"] == "stalled"

    calculated = call_tool(server, "calculate_abv", {"original_gravity": 1.052, "final_gravity": 1.010})
    assert calculated["structuredContent"]["abv_percent"] == 5.51
    assert calculated["structuredContent"]["apparent_attenuation_percent"] == 80.77


def test_tool_errors_are_returned_as_tool_results(store: BatchStore):
    server = HomebrewMCPServer(store)
    unknown = call_tool(server, "not_a_tool")
    assert unknown["isError"] is True
    assert "Unknown tool" in unknown["content"][0]["text"]

    invalid = call_tool(server, "calculate_abv", {"original_gravity": 1.010, "final_gravity": 1.052})
    assert invalid["isError"] is True
    assert "cannot be higher" in invalid["content"][0]["text"]

    missing = call_tool(server, "get_batch", {"batch_id": "b-0000000000"})
    assert missing["isError"] is True
    assert "no batch found" in missing["content"][0]["text"]


def test_export_tool(store: BatchStore, tmp_path):
    server = HomebrewMCPServer(store)
    call_tool(server, "create_batch", {"name": "One", "brew_date": "2026-11-01", "batch_size": 19})
    destination = tmp_path / "export.json"
    result = call_tool(server, "export_json", {"output_path": str(destination)})
    assert result["isError"] is False
    assert result["structuredContent"]["batch_count"] == 1
    assert json.loads(destination.read_text(encoding="utf-8"))["batch_count"] == 1


def test_run_stdio_newline_protocol(store: BatchStore):
    server = HomebrewMCPServer(store)
    lines = [
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
        "",
    ]
    stdout = io.StringIO()
    run_stdio(server, io.StringIO("\n".join(lines)), stdout)
    responses = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert len(responses) == 2
    assert responses[0] == {"jsonrpc": "2.0", "id": 1, "result": {}}
    assert responses[1]["id"] == 2
    assert len(responses[1]["result"]["tools"]) == len(TOOLS)


def test_run_stdio_reports_parse_errors(store: BatchStore):
    server = HomebrewMCPServer(store)
    stdout = io.StringIO()
    run_stdio(server, io.StringIO("{not json}\n"), stdout)
    response = json.loads(stdout.getvalue())
    assert response["error"]["code"] == -32700

def test_yeast_defaults_to_brew_date_and_status_can_change(store: BatchStore):
    server = HomebrewMCPServer(store)
    created = call_tool(server, "create_batch", {"name": "One", "brew_date": "2026-11-01", "batch_size": 19})
    batch_id = created["structuredContent"]["batch"]["id"]
    yeast = call_tool(
        server,
        "log_yeast",
        {"batch_id": batch_id, "strain": "US-05", "amount": 11.5, "unit": "g", "pitch_date": ""},
    )
    assert yeast["structuredContent"]["yeast"]["pitch_date"] == "2026-11-01"

    changed = call_tool(server, "set_batch_status", {"batch_id": batch_id, "status": "archived"})
    assert changed["structuredContent"]["batch"]["status"] == "archived"
    active = call_tool(server, "list_batches", {"status": "active"})
    assert active["structuredContent"]["count"] == 0
