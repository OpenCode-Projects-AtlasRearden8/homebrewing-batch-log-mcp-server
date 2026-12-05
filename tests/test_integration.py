from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_session(tmp_path: Path):
    data_dir = tmp_path / "data"
    export_path = tmp_path / "export.json"
    messages = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "integration-test", "version": "1.0"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "create_batch",
                "arguments": {
                    "name": "Autumn IPA",
                    "brew_date": "2026-11-01",
                    "batch_size": 5,
                    "batch_size_unit": "gal",
                    "style": "American IPA",
                    "notes": "Back porch brew day.",
                },
            },
        },
    ]
    payload = "\n".join(json.dumps(message) for message in messages) + "\n"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    process = subprocess.run(
        [sys.executable, "-m", "homebrew_batch_log_mcp", "--data-dir", str(data_dir)],
        input=payload,
        text=True,
        capture_output=True,
        cwd=str(ROOT),
        env=env,
        timeout=60,
    )
    assert process.returncode == 0, process.stderr
    responses = [json.loads(line) for line in process.stdout.splitlines() if line.strip()]
    assert len(responses) == 2, process.stdout
    by_id = {response["id"]: response for response in responses}
    batch_id = by_id[2]["result"]["structuredContent"]["batch"]["id"]

    follow_up = [
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "add_ingredient",
                "arguments": {
                    "batch_id": batch_id,
                    "name": "Maris Otter",
                    "kind": "grain",
                    "amount": 10,
                    "unit": "lb",
                    "added_at": "mash",
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "log_yeast",
                "arguments": {
                    "batch_id": batch_id,
                    "strain": "US-05",
                    "lab": "Fermentis",
                    "form": "dry",
                    "amount": 11.5,
                    "unit": "g",
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "add_gravity_reading",
                "arguments": {"batch_id": batch_id, "date": "2026-11-01", "specific_gravity": 1.052, "notes": "OG"},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {
                "name": "add_gravity_reading",
                "arguments": {"batch_id": batch_id, "date": "2026-11-09", "specific_gravity": 1.052},
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": "check_fermentation", "arguments": {"batch_id": batch_id}},
        },
        {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {
                "name": "log_bottling",
                "arguments": {
                    "batch_id": batch_id,
                    "bottling_date": "2026-11-20",
                    "final_gravity": 1.010,
                    "priming_sugar_g": 120,
                    "bottles": 24,
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 9,
            "method": "tools/call",
            "params": {"name": "get_batch", "arguments": {"batch_id": batch_id}},
        },
        {
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {"name": "list_batches", "arguments": {}},
        },
        {
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {"name": "export_json", "arguments": {"output_path": str(export_path)}},
        },
    ]
    payload = "\n".join(json.dumps(message) for message in follow_up) + "\n"
    process = subprocess.run(
        [sys.executable, "-m", "homebrew_batch_log_mcp", "--data-dir", str(data_dir)],
        input=payload,
        text=True,
        capture_output=True,
        cwd=str(ROOT),
        env=env,
        timeout=60,
    )
    assert process.returncode == 0, process.stderr
    responses = [json.loads(line) for line in process.stdout.splitlines() if line.strip()]
    assert len(responses) == len(follow_up), process.stdout
    return batch_id, data_dir, export_path, {response["id"]: response for response in responses}


def test_full_stdio_session_creates_plain_local_files(tmp_path):
    batch_id, data_dir, export_path, by_id = run_session(tmp_path)
    batch_file = data_dir / "batches" / f"{batch_id}.json"
    assert batch_file.exists()
    stored = json.loads(batch_file.read_text(encoding="utf-8"))
    assert stored["name"] == "Autumn IPA"
    assert stored["ingredients"][0]["name"] == "Maris Otter"
    assert stored["yeast"][0]["strain"] == "US-05"
    assert len(stored["gravity_readings"]) == 2
    assert stored["bottling"]["final_gravity"] == 1.010

    stalled = by_id[7]["result"]["structuredContent"]
    assert stalled["stalled"] is True
    assert stalled["days_between_readings"] == 8

    final_analysis = by_id[9]["result"]["structuredContent"]["analysis"]
    assert final_analysis["abv_percent"] == 5.51
    assert final_analysis["apparent_attenuation_percent"] == 80.77
    assert final_analysis["fermentation"]["status"] == "complete"

    listing = by_id[10]["result"]["structuredContent"]
    assert listing["count"] == 1
    assert listing["batches"][0]["abv_percent"] == 5.51

    export = by_id[11]["result"]["structuredContent"]
    assert export["batch_count"] == 1
    exported = json.loads(export_path.read_text(encoding="utf-8"))
    assert exported["batch_count"] == 1
    assert exported["batches"][0]["id"] == batch_id


def test_each_tool_call_response_is_json_rpc_shaped(tmp_path):
    _, _, _, by_id = run_session(tmp_path)
    for response in by_id.values():
        assert response["jsonrpc"] == "2.0"
        assert "error" not in response
        assert response["result"]["isError"] is False
        assert response["result"]["content"][0]["type"] == "text"
        json.loads(response["result"]["content"][0]["text"])
