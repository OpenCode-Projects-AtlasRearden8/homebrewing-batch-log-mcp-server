"""MCP stdio server for local homebrew batch logs."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, TextIO

from . import __version__
from .brewing import compute_attenuation, compute_abv, validate_gravity, validate_stall_thresholds
from .errors import HomebrewError, ValidationError
from .store import BatchStore

SERVER_NAME = "homebrew-batch-log"
DEFAULT_PROTOCOL_VERSION = "2025-06-18"


def _tool(
    name: str,
    description: str,
    properties: Dict[str, Any],
    required: Optional[List[str]] = None,
) -> Dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": properties,
            "required": required or [],
            "additionalProperties": False,
        },
    }


TOOLS: List[Dict[str, Any]] = [
    _tool(
        "create_batch",
        "Start a new brew batch and save it as a plain JSON file on this computer.",
        {
            "name": {"type": "string", "minLength": 1, "maxLength": 120, "description": "Batch name, e.g. 'Autumn IPA'."},
            "brew_date": {"type": "string", "description": "Brew day in YYYY-MM-DD format."},
            "batch_size": {"type": "number", "exclusiveMinimum": 0, "description": "Size of the batch."},
            "batch_size_unit": {"type": "string", "enum": ["L", "gal"], "default": "L"},
            "style": {"type": "string", "maxLength": 120, "description": "Beer style, e.g. 'American IPA'."},
            "notes": {"type": "string", "description": "Free-form brew-day notes."},
        },
        ["name", "brew_date", "batch_size"],
    ),
    _tool(
        "add_ingredient",
        "Add a grain, hop, extract, adjunct, fining, or other ingredient to a batch.",
        {
            "batch_id": {"type": "string", "description": "Batch id such as b-1a2b3c4d5e."},
            "name": {"type": "string", "minLength": 1, "maxLength": 160},
            "kind": {
                "type": "string",
                "enum": ["grain", "malt_extract", "hop", "yeast", "adjunct", "fining", "water_treatment", "other"],
            },
            "amount": {"type": "number", "exclusiveMinimum": 0},
            "unit": {"type": "string", "minLength": 1, "maxLength": 30, "description": "e.g. kg, g, oz, lb, L."},
            "added_at": {"type": "string", "maxLength": 80, "description": "Stage such as mash, boil, flameout, or dry hop."},
            "notes": {"type": "string"},
        },
        ["batch_id", "name", "kind", "amount", "unit"],
    ),
    _tool(
        "log_yeast",
        "Record the yeast strain, lab, form, pitch amount, and pitch date for a batch.",
        {
            "batch_id": {"type": "string"},
            "strain": {"type": "string", "minLength": 1, "maxLength": 160, "description": "e.g. US-05 or WLP001."},
            "lab": {"type": "string", "maxLength": 120, "description": "e.g. Fermentis or White Labs."},
            "form": {"type": "string", "enum": ["dry", "liquid", "slurry", "other"], "default": "dry"},
            "amount": {"type": "number", "exclusiveMinimum": 0},
            "unit": {"type": "string", "minLength": 1, "maxLength": 30, "description": "e.g. g, pack, vial, mL."},
            "pitch_date": {"type": "string", "description": "YYYY-MM-DD; defaults to the batch brew date."},
            "notes": {"type": "string"},
        },
        ["batch_id", "strain", "amount", "unit"],
    ),
    _tool(
        "add_gravity_reading",
        "Log a specific gravity reading by date, with optional temperature and notes.",
        {
            "batch_id": {"type": "string"},
            "date": {"type": "string", "description": "Reading date in YYYY-MM-DD format."},
            "specific_gravity": {"type": "number", "description": "e.g. 1.052."},
            "temperature_c": {"type": "number", "description": "Sample temperature in Celsius."},
            "notes": {"type": "string", "description": "e.g. 'OG' or 'dry hop day'."},
        },
        ["batch_id", "date", "specific_gravity"],
    ),
    _tool(
        "log_bottling",
        "Record a bottling date, optional final gravity, priming sugar, bottle count, and notes. Marks the batch bottled.",
        {
            "batch_id": {"type": "string"},
            "bottling_date": {"type": "string", "description": "Bottling date in YYYY-MM-DD format."},
            "final_gravity": {"type": "number", "description": "Final gravity at bottling, e.g. 1.010."},
            "priming_sugar_g": {"type": "number", "minimum": 0, "description": "Priming sugar in grams."},
            "bottles": {"type": "integer", "minimum": 1, "description": "Number of bottles filled."},
            "notes": {"type": "string"},
        },
        ["batch_id", "bottling_date"],
    ),
    _tool(
        "get_batch",
        "Get a full batch with ingredients, yeast, gravity readings, bottling data, ABV, and fermentation status.",
        {"batch_id": {"type": "string"}},
        ["batch_id"],
    ),
    _tool(
        "list_batches",
        "List saved batches, newest brew date first, with ABV and stall status for each.",
        {"status": {"type": "string", "enum": ["active", "bottled", "archived"], "description": "Optional status filter."}},
    ),
    _tool(
        "calculate_abv",
        "Calculate ABV and apparent attenuation from original and final gravity without saving anything.",
        {
            "original_gravity": {"type": "number", "description": "Original gravity, e.g. 1.052."},
            "final_gravity": {"type": "number", "description": "Final gravity, e.g. 1.010."},
        },
        ["original_gravity", "final_gravity"],
    ),
    _tool(
        "check_fermentation",
        "Check whether a batch looks stalled by comparing its two latest gravity readings.",
        {
            "batch_id": {"type": "string"},
            "stall_days": {"type": "integer", "minimum": 1, "default": 7, "description": "Days between readings before a stall can be flagged."},
            "min_drop": {"type": "number", "minimum": 0, "default": 0.002, "description": "Smallest gravity drop considered progress."},
        },
        ["batch_id"],
    ),
    _tool(
        "set_batch_status",
        "Change a batch status to active, bottled, or archived.",
        {
            "batch_id": {"type": "string"},
            "status": {"type": "string", "enum": ["active", "bottled", "archived"]},
        },
        ["batch_id", "status"],
    ),
    _tool(
        "export_json",
        "Write every saved batch to one JSON export file. Defaults to <data-dir>/exports/.",
        {"output_path": {"type": "string", "description": "Optional .json path. Relative paths resolve from the current directory."}},
    ),
]


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _text_result(payload: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}],
        "structuredContent": payload,
        "isError": False,
    }


def _error_result(message: str) -> Dict[str, Any]:
    return {"content": [{"type": "text", "text": message}], "isError": True}


def _jsonrpc_error(request_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


class HomebrewMCPServer:
    """MCP request handler backed by a :class:`BatchStore`."""

    def __init__(self, store: BatchStore) -> None:
        self.store = store
        self.server_info = {"name": SERVER_NAME, "version": __version__}
        self.handlers = {
            "create_batch": self._create_batch,
            "add_ingredient": self._add_ingredient,
            "log_yeast": self._log_yeast,
            "add_gravity_reading": self._add_gravity_reading,
            "log_bottling": self._log_bottling,
            "get_batch": self._get_batch,
            "list_batches": self._list_batches,
            "calculate_abv": self._calculate_abv,
            "check_fermentation": self._check_fermentation,
            "set_batch_status": self._set_batch_status,
            "export_json": self._export_json,
        }

    def dispatch(self, message: Any) -> Optional[Any]:
        if isinstance(message, list):
            if not message:
                return _jsonrpc_error(None, -32600, "Invalid Request")
            responses = [self.dispatch(item) for item in message]
            collected = [response for response in responses if response is not None]
            return collected or None
        if not isinstance(message, dict):
            return _jsonrpc_error(None, -32600, "Invalid Request")

        request_id = message.get("id")
        has_id = "id" in message
        method = message.get("method")
        if not isinstance(method, str):
            return None if not has_id else _jsonrpc_error(request_id, -32600, "Invalid Request")

        try:
            if method == "initialize":
                result = self._initialize(message.get("params") or {})
            elif method in ("notifications/initialized", "notifications/cancelled"):
                return None
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                result = self._tools_call(message.get("params"))
            elif method == "resources/list":
                result = {"resources": []}
            elif method == "prompts/list":
                result = {"prompts": []}
            else:
                return None if not has_id else _jsonrpc_error(request_id, -32601, f"Method not found: {method}")
        except ValidationError as exc:
            return None if not has_id else _jsonrpc_error(request_id, -32602, str(exc))
        except Exception as exc:  # pragma: no cover - last-resort guard
            print(f"{SERVER_NAME}: unexpected error: {exc}", file=sys.stderr)
            return None if not has_id else _jsonrpc_error(request_id, -32603, "Internal error")

        if not has_id:
            return None
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    def _initialize(self, params: Any) -> Dict[str, Any]:
        requested = params.get("protocolVersion") if isinstance(params, dict) else None
        version = requested if isinstance(requested, str) and requested else DEFAULT_PROTOCOL_VERSION
        return {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": self.server_info,
            "instructions": (
                "Log homebrew batches, ingredients, yeast, gravity readings, and bottling dates. "
                "Data stays in plain JSON files under the configured local data directory."
            ),
        }

    def _tools_call(self, params: Any) -> Dict[str, Any]:
        if not isinstance(params, dict):
            raise ValidationError("tools/call params must be an object")
        name = params.get("name")
        arguments = params.get("arguments", {})
        if arguments is None:
            arguments = {}
        if not isinstance(name, str) or not name:
            raise ValidationError("tools/call requires a tool name")
        if not isinstance(arguments, dict):
            raise ValidationError("tools/call arguments must be an object")
        handler = self.handlers.get(name)
        if handler is None:
            return _error_result(f"Unknown tool: {name}")
        try:
            payload = handler(arguments)
        except HomebrewError as exc:
            return _error_result(str(exc))
        except Exception as exc:
            print(f"{SERVER_NAME}: tool {name} failed: {exc}", file=sys.stderr)
            return _error_result(f"Internal error while running {name}")
        return _text_result(payload)

    def _create_batch(self, args: Dict[str, Any]) -> Dict[str, Any]:
        batch = self.store.create_batch(
            name=args.get("name"),
            brew_date=args.get("brew_date"),
            batch_size=args.get("batch_size"),
            batch_size_unit=args.get("batch_size_unit", "L"),
            style=args.get("style", ""),
            notes=args.get("notes", ""),
        )
        return {"batch": batch, "analysis": self.store.analysis(batch)}

    def _add_ingredient(self, args: Dict[str, Any]) -> Dict[str, Any]:
        batch_id = args.get("batch_id")
        ingredient = self.store.add_ingredient(
            batch_id=batch_id,
            name=args.get("name"),
            kind=args.get("kind"),
            amount=args.get("amount"),
            unit=args.get("unit"),
            added_at=args.get("added_at", ""),
            notes=args.get("notes", ""),
        )
        batch = self.store.get(batch_id)
        return {
            "batch_id": batch_id,
            "ingredient": ingredient,
            "ingredient_count": len(batch["ingredients"]),
            "analysis": self.store.analysis(batch),
        }

    def _log_yeast(self, args: Dict[str, Any]) -> Dict[str, Any]:
        batch_id = args.get("batch_id")
        pitch_date = args.get("pitch_date")
        if pitch_date == "":
            pitch_date = None
        entry = self.store.log_yeast(
            batch_id=batch_id,
            strain=args.get("strain"),
            lab=args.get("lab", ""),
            form=args.get("form", "dry"),
            amount=args.get("amount"),
            unit=args.get("unit"),
            pitch_date=pitch_date,
            notes=args.get("notes", ""),
        )
        batch = self.store.get(batch_id)
        return {
            "batch_id": batch_id,
            "yeast": entry,
            "yeast_count": len(batch["yeast"]),
            "analysis": self.store.analysis(batch),
        }

    def _add_gravity_reading(self, args: Dict[str, Any]) -> Dict[str, Any]:
        batch_id = args.get("batch_id")
        reading = self.store.add_gravity_reading(
            batch_id=batch_id,
            date=args.get("date"),
            specific_gravity=args.get("specific_gravity"),
            temperature_c=args.get("temperature_c"),
            notes=args.get("notes", ""),
        )
        batch = self.store.get(batch_id)
        return {
            "batch_id": batch_id,
            "reading": reading,
            "reading_count": len(batch["gravity_readings"]),
            "analysis": self.store.analysis(batch),
        }

    def _log_bottling(self, args: Dict[str, Any]) -> Dict[str, Any]:
        batch_id = args.get("batch_id")
        final_gravity = args.get("final_gravity")
        if final_gravity == "":
            final_gravity = None
        bottling = self.store.log_bottling(
            batch_id=batch_id,
            bottling_date=args.get("bottling_date"),
            final_gravity=final_gravity,
            priming_sugar_g=args.get("priming_sugar_g"),
            bottles=args.get("bottles"),
            notes=args.get("notes", ""),
        )
        batch = self.store.get(batch_id)
        return {"batch_id": batch_id, "bottling": bottling, "analysis": self.store.analysis(batch)}

    def _get_batch(self, args: Dict[str, Any]) -> Dict[str, Any]:
        batch = self.store.get(args.get("batch_id"))
        return {"batch": batch, "analysis": self.store.analysis(batch)}

    def _list_batches(self, args: Dict[str, Any]) -> Dict[str, Any]:
        status = args.get("status")
        if status == "":
            status = None
        batches = self.store.list(status)
        summaries = []
        for batch in batches:
            analysis = self.store.analysis(batch)
            summaries.append(
                {
                    "id": batch["id"],
                    "name": batch["name"],
                    "style": batch.get("style", ""),
                    "brew_date": batch["brew_date"],
                    "batch_size": batch["batch_size"],
                    "batch_size_unit": batch["batch_size_unit"],
                    "status": batch["status"],
                    "abv_percent": analysis["abv_percent"],
                    "stalled": analysis["fermentation"]["stalled"],
                    "fermentation_status": analysis["fermentation"]["status"],
                }
            )
        return {"count": len(summaries), "batches": summaries}

    def _calculate_abv(self, args: Dict[str, Any]) -> Dict[str, Any]:
        original_gravity = validate_gravity(args.get("original_gravity"), "original_gravity")
        final_gravity = validate_gravity(args.get("final_gravity"), "final_gravity")
        return {
            "original_gravity": original_gravity,
            "final_gravity": final_gravity,
            "abv_percent": compute_abv(original_gravity, final_gravity),
            "apparent_attenuation_percent": compute_attenuation(original_gravity, final_gravity),
        }

    def _check_fermentation(self, args: Dict[str, Any]) -> Dict[str, Any]:
        batch_id = args.get("batch_id")
        batch = self.store.get(batch_id)
        days, drop = validate_stall_thresholds(args.get("stall_days"), args.get("min_drop"))
        analysis = self.store.analysis(batch, days, drop)
        fermentation = analysis["fermentation"]
        return {
            "batch_id": batch_id,
            "stalled": fermentation["stalled"],
            "status": fermentation["status"],
            "days_between_readings": fermentation["days_between_readings"],
            "gravity_drop": fermentation["gravity_drop"],
            "message": fermentation["message"],
            "thresholds": {"stall_days": days, "min_drop": drop},
        }

    def _set_batch_status(self, args: Dict[str, Any]) -> Dict[str, Any]:
        batch = self.store.set_status(args.get("batch_id"), args.get("status"))
        return {"batch": batch, "analysis": self.store.analysis(batch)}

    def _export_json(self, args: Dict[str, Any]) -> Dict[str, Any]:
        result = self.store.export(args.get("output_path"))
        result["exported_at"] = _iso_now()
        return result


def run_stdio(server: HomebrewMCPServer, stdin: TextIO, stdout: TextIO) -> None:
    """Serve newline-delimited JSON-RPC messages until stdin closes."""

    for raw_line in stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError as exc:
            response: Any = _jsonrpc_error(None, -32700, f"Parse error: {exc.msg}")
        else:
            response = server.dispatch(message)
        if response is not None:
            stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            stdout.flush()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="homebrew-batch-log-mcp",
        description="Local-first stdio MCP server for homebrew batch logs.",
    )
    parser.add_argument(
        "--data-dir",
        default=os.environ.get("HOMEBREW_LOG_DIR", "data"),
        help="Directory for plain JSON batch files (default: ./data or $HOMEBREW_LOG_DIR).",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    options = parser.parse_args(argv)

    for stream in (sys.stdin, sys.stdout):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")

    store = BatchStore(options.data_dir)
    server = HomebrewMCPServer(store)
    try:
        run_stdio(server, sys.stdin, sys.stdout)
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
