"""Plain-file JSON storage for homebrew batches."""

from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from .brewing import (
    analyze_batch,
    clean_text,
    new_id,
    parse_iso_date,
    utc_now,
    validate_gravity,
    validate_optional_number,
    validate_positive,
    validate_stall_thresholds,
)
from .errors import NotFoundError, ValidationError

SCHEMA_VERSION = 1
BATCH_ID_RE = re.compile(r"^b-[0-9a-f]{10}$")
INGREDIENT_KINDS = {
    "grain",
    "malt_extract",
    "hop",
    "yeast",
    "adjunct",
    "fining",
    "water_treatment",
    "other",
}
YEAST_FORMS = {"dry", "liquid", "slurry", "other"}
BATCH_STATUSES = {"active", "bottled", "archived"}
UNIT_ALIASES = {
    "l": "L",
    "liter": "L",
    "liters": "L",
    "litre": "L",
    "litres": "L",
    "gal": "gal",
    "gallon": "gal",
    "gallons": "gal",
}


def _normalize_unit(value: Any) -> str:
    text = clean_text(value, "batch_size_unit", required=True, max_length=20)
    normalized = UNIT_ALIASES.get(text.lower())
    if normalized is None:
        raise ValidationError("batch_size_unit must be L or gal")
    return normalized


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    os.replace(temporary, path)


class BatchStore:
    """Read and write one JSON file per batch beneath a local data directory."""

    def __init__(self, data_dir: Any) -> None:
        self.data_dir = Path(data_dir).expanduser().resolve()
        self.batches_dir = self.data_dir / "batches"
        self.batches_dir.mkdir(parents=True, exist_ok=True)

    def _batch_path(self, batch_id: str) -> Path:
        if not isinstance(batch_id, str) or not BATCH_ID_RE.match(batch_id):
            raise ValidationError("batch_id must look like b- followed by 10 lowercase hex characters")
        return self.batches_dir / f"{batch_id}.json"

    def save(self, batch: Dict[str, Any]) -> None:
        _write_json(self._batch_path(batch["id"]), batch)

    def create_batch(
        self,
        *,
        name: Any,
        brew_date: Any,
        batch_size: Any,
        batch_size_unit: Any = "L",
        style: Any = "",
        notes: Any = "",
    ) -> Dict[str, Any]:
        now = utc_now()
        batch = {
            "schema_version": SCHEMA_VERSION,
            "id": new_id("b"),
            "name": clean_text(name, "name", required=True, max_length=120),
            "style": clean_text(style, "style", max_length=120),
            "brew_date": parse_iso_date(brew_date, "brew_date").isoformat(),
            "batch_size": validate_positive(batch_size, "batch_size"),
            "batch_size_unit": _normalize_unit(batch_size_unit),
            "status": "active",
            "notes": clean_text(notes, "notes"),
            "created_at": now,
            "updated_at": now,
            "ingredients": [],
            "yeast": [],
            "gravity_readings": [],
            "bottling": None,
        }
        self.save(batch)
        return copy.deepcopy(batch)

    def get(self, batch_id: str) -> Dict[str, Any]:
        path = self._batch_path(batch_id)
        if not path.exists():
            raise NotFoundError(f"no batch found with id {batch_id}")
        try:
            with path.open("r", encoding="utf-8") as handle:
                batch = json.load(handle)
        except (OSError, json.JSONDecodeError) as exc:
            raise ValidationError(f"could not read batch {batch_id}: {exc}") from exc
        if not isinstance(batch, dict) or batch.get("id") != batch_id:
            raise ValidationError(f"batch file for {batch_id} is malformed")
        return batch

    def _update(self, batch_id: str, mutation: Any) -> Dict[str, Any]:
        batch = self.get(batch_id)
        mutation(batch)
        batch["updated_at"] = utc_now()
        self.save(batch)
        return copy.deepcopy(batch)

    def list(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        if status is not None and status not in BATCH_STATUSES:
            raise ValidationError("status must be active, bottled, or archived")
        batches: List[Dict[str, Any]] = []
        for path in sorted(self.batches_dir.glob("b-*.json")):
            try:
                with path.open("r", encoding="utf-8") as handle:
                    batch = json.load(handle)
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(batch, dict) or "id" not in batch:
                continue
            if status is not None and batch.get("status") != status:
                continue
            batches.append(batch)
        batches.sort(key=lambda item: (item.get("brew_date", ""), item.get("created_at", "")), reverse=True)
        return copy.deepcopy(batches)

    def add_ingredient(
        self,
        *,
        batch_id: str,
        name: Any,
        kind: Any,
        amount: Any,
        unit: Any,
        added_at: Any = "",
        notes: Any = "",
    ) -> Dict[str, Any]:
        kind_text = clean_text(kind, "kind", required=True, max_length=40).lower()
        if kind_text not in INGREDIENT_KINDS:
            raise ValidationError("kind must be one of: " + ", ".join(sorted(INGREDIENT_KINDS)))
        ingredient = {
            "id": new_id("i"),
            "name": clean_text(name, "name", required=True, max_length=160),
            "kind": kind_text,
            "amount": validate_positive(amount, "amount"),
            "unit": clean_text(unit, "unit", required=True, max_length=30),
            "added_at": clean_text(added_at, "added_at", max_length=80),
            "notes": clean_text(notes, "notes"),
        }

        def mutation(batch: Dict[str, Any]) -> None:
            batch["ingredients"].append(ingredient)

        self._update(batch_id, mutation)
        return copy.deepcopy(ingredient)

    def log_yeast(
        self,
        *,
        batch_id: str,
        strain: Any,
        lab: Any = "",
        form: Any = "dry",
        amount: Any,
        unit: Any,
        pitch_date: Any = None,
        notes: Any = "",
    ) -> Dict[str, Any]:
        form_text = clean_text(form, "form", required=True, max_length=20).lower()
        if form_text not in YEAST_FORMS:
            raise ValidationError("form must be one of: " + ", ".join(sorted(YEAST_FORMS)))
        batch = self.get(batch_id)
        date_text = (
            parse_iso_date(pitch_date, "pitch_date").isoformat()
            if pitch_date is not None
            else batch["brew_date"]
        )
        entry = {
            "id": new_id("y"),
            "strain": clean_text(strain, "strain", required=True, max_length=160),
            "lab": clean_text(lab, "lab", max_length=120),
            "form": form_text,
            "amount": validate_positive(amount, "amount"),
            "unit": clean_text(unit, "unit", required=True, max_length=30),
            "pitch_date": date_text,
            "notes": clean_text(notes, "notes"),
        }

        def mutation(target: Dict[str, Any]) -> None:
            target["yeast"].append(entry)

        self._update(batch_id, mutation)
        return copy.deepcopy(entry)

    def add_gravity_reading(
        self,
        *,
        batch_id: str,
        date: Any,
        specific_gravity: Any,
        temperature_c: Any = None,
        notes: Any = "",
    ) -> Dict[str, Any]:
        reading = {
            "id": new_id("g"),
            "date": parse_iso_date(date, "date").isoformat(),
            "specific_gravity": validate_gravity(specific_gravity),
            "temperature_c": validate_optional_number(temperature_c, "temperature_c", allow_zero=True),
            "notes": clean_text(notes, "notes"),
        }

        def mutation(batch: Dict[str, Any]) -> None:
            batch["gravity_readings"].append(reading)

        self._update(batch_id, mutation)
        return copy.deepcopy(reading)

    def log_bottling(
        self,
        *,
        batch_id: str,
        bottling_date: Any,
        final_gravity: Any = None,
        priming_sugar_g: Any = None,
        bottles: Any = None,
        notes: Any = "",
    ) -> Dict[str, Any]:
        bottle_count: Optional[int] = None
        if bottles is not None and bottles != "":
            raw = validate_positive(bottles, "bottles")
            if raw != int(raw):
                raise ValidationError("bottles must be a whole number")
            bottle_count = int(raw)
        bottling = {
            "bottling_date": parse_iso_date(bottling_date, "bottling_date").isoformat(),
            "final_gravity": (
                validate_gravity(final_gravity, "final_gravity") if final_gravity is not None else None
            ),
            "priming_sugar_g": validate_optional_number(priming_sugar_g, "priming_sugar_g", allow_zero=True),
            "bottles": bottle_count,
            "notes": clean_text(notes, "notes"),
        }

        def mutation(batch: Dict[str, Any]) -> None:
            batch["bottling"] = bottling
            batch["status"] = "bottled"

        self._update(batch_id, mutation)
        return copy.deepcopy(bottling)

    def set_status(self, batch_id: str, status: Any) -> Dict[str, Any]:
        status_text = clean_text(status, "status", required=True, max_length=20).lower()
        if status_text not in BATCH_STATUSES:
            raise ValidationError("status must be active, bottled, or archived")

        def mutation(batch: Dict[str, Any]) -> None:
            batch["status"] = status_text

        self._update(batch_id, mutation)
        return self.get(batch_id)

    def analysis(self, batch: Dict[str, Any], stall_days: Any = None, min_drop: Any = None) -> Dict[str, Any]:
        days, drop = validate_stall_thresholds(stall_days, min_drop)
        return analyze_batch(batch, days, drop)

    def export(self, output_path: Any = None) -> Dict[str, Any]:
        batches = self.list()
        if output_path is None or str(output_path).strip() == "":
            stamp = utc_now().replace(":", "").replace("-", "")
            destination = self.data_dir / "exports" / f"homebrew-export-{stamp}.json"
        else:
            destination = Path(str(output_path)).expanduser()
            if destination.suffix.lower() != ".json":
                raise ValidationError("output_path must end with .json")
            if not destination.is_absolute():
                destination = (Path.cwd() / destination).resolve()
            else:
                destination = destination.resolve()
        if destination.exists() and destination.is_dir():
            raise ValidationError("output_path points to a directory, not a file")
        payload = {
            "schema_version": SCHEMA_VERSION,
            "exported_at": utc_now(),
            "batch_count": len(batches),
            "batches": batches,
        }
        _write_json(destination, payload)
        return {
            "path": str(destination),
            "batch_count": len(batches),
            "bytes": destination.stat().st_size,
        }
