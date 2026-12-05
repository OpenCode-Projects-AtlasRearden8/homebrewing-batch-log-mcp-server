from __future__ import annotations

import json
from pathlib import Path

import pytest

from homebrew_batch_log_mcp.errors import ValidationError
from homebrew_batch_log_mcp.store import BatchStore

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "schema" / "batch.schema.json"


def load_schema():
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def full_batch(store: BatchStore):
    batch = store.create_batch(
        name="Autumn IPA",
        brew_date="2026-11-01",
        batch_size=5,
        batch_size_unit="gal",
        style="American IPA",
        notes="Brewed on the back porch.",
    )
    batch_id = batch["id"]
    store.add_ingredient(
        batch_id=batch_id,
        name="Marris Otter",
        kind="grain",
        amount=10,
        unit="lb",
        added_at="mash",
        notes="Crush a little fine.",
    )
    store.log_yeast(
        batch_id=batch_id,
        strain="US-05",
        lab="Fermentis",
        form="dry",
        amount=11.5,
        unit="g",
        notes="Rehydrated.",
    )
    store.add_gravity_reading(
        batch_id=batch_id,
        date="2026-11-01",
        specific_gravity=1.052,
        temperature_c=20.0,
        notes="OG",
    )
    store.log_bottling(
        batch_id=batch_id,
        bottling_date="2026-11-20",
        final_gravity=1.010,
        priming_sugar_g=120,
        bottles=24,
        notes="Bottled with corn sugar.",
    )
    return store.get(batch_id)


def test_schema_document_is_valid_json_and_has_required_fields():
    schema = load_schema()
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["type"] == "object"
    assert {
        "schema_version",
        "id",
        "name",
        "brew_date",
        "batch_size",
        "batch_size_unit",
        "status",
        "ingredients",
        "yeast",
        "gravity_readings",
        "bottling",
    }.issubset(set(schema["required"]))


def test_created_batch_matches_schema(store: BatchStore):
    jsonschema = pytest.importorskip("jsonschema")
    from jsonschema import FormatChecker

    batch = full_batch(store)
    jsonschema.validate(instance=batch, schema=load_schema(), format_checker=FormatChecker())


def test_schema_rejects_missing_name(store: BatchStore):
    jsonschema = pytest.importorskip("jsonschema")
    schema = load_schema()
    batch = full_batch(store)
    del batch["name"]
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(instance=batch, schema=schema)


def test_schema_rejects_bad_gravity(store: BatchStore):
    jsonschema = pytest.importorskip("jsonschema")
    schema = load_schema()
    batch = full_batch(store)
    batch["gravity_readings"][0]["specific_gravity"] = 2.0
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(instance=batch, schema=schema)


def test_store_rejects_values_schema_would_reject(store: BatchStore):
    batch = store.create_batch(name="One", brew_date="2026-11-01", batch_size=19)
    with pytest.raises(ValidationError):
        store.add_gravity_reading(batch_id=batch["id"], date="2026-11-02", specific_gravity=2.0)
    with pytest.raises(ValidationError):
        store.add_ingredient(
            batch_id=batch["id"], name="Hop", kind="hop", amount=0, unit="oz"
        )
