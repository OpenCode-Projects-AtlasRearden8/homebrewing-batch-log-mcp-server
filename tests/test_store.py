from __future__ import annotations

import json
from pathlib import Path

import pytest

from homebrew_batch_log_mcp.errors import NotFoundError, ValidationError
from homebrew_batch_log_mcp.store import BatchStore


def test_create_batch_writes_one_plain_json_file(store: BatchStore):
    batch = store.create_batch(
        name="Autumn IPA",
        brew_date="2026-11-01",
        batch_size=5,
        batch_size_unit="gal",
        style="American IPA",
        notes="Pitched a little warm.",
    )
    path = store.batches_dir / f"{batch['id']}.json"
    assert path.exists()
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk == batch
    assert batch["status"] == "active"
    assert batch["batch_size_unit"] == "gal"
    assert batch["gravity_readings"] == []


def test_get_and_list_round_trip(store: BatchStore):
    first = store.create_batch(name="Autumn IPA", brew_date="2026-11-01", batch_size=19)
    second = store.create_batch(name="Winter Stout", brew_date="2026-12-01", batch_size=19)
    reloaded = BatchStore(store.data_dir)
    assert reloaded.get(first["id"])["name"] == "Autumn IPA"
    listed = reloaded.list()
    assert [item["id"] for item in listed] == [second["id"], first["id"]]


def test_full_batch_lifecycle(store: BatchStore):
    batch = store.create_batch(name="Autumn IPA", brew_date="2026-11-01", batch_size=19, style="IPA")
    batch_id = batch["id"]

    ingredient = store.add_ingredient(
        batch_id=batch_id,
        name="Maris Otter",
        kind="grain",
        amount=4.5,
        unit="kg",
        added_at="mash",
    )
    yeast = store.log_yeast(
        batch_id=batch_id,
        strain="US-05",
        lab="Fermentis",
        form="dry",
        amount=11.5,
        unit="g",
    )
    first = store.add_gravity_reading(batch_id=batch_id, date="2026-11-01", specific_gravity=1.052, notes="OG")
    second = store.add_gravity_reading(batch_id=batch_id, date="2026-11-09", specific_gravity=1.010)
    bottling = store.log_bottling(
        batch_id=batch_id,
        bottling_date="2026-11-20",
        final_gravity=1.010,
        priming_sugar_g=120,
        bottles=24,
    )

    loaded = store.get(batch_id)
    assert loaded["ingredients"] == [ingredient]
    assert loaded["yeast"] == [yeast]
    assert loaded["gravity_readings"] == [first, second]
    assert loaded["bottling"] == bottling
    assert loaded["status"] == "bottled"
    assert yeast["pitch_date"] == "2026-11-01"

    analysis = store.analysis(loaded)
    assert analysis["original_gravity"] == 1.052
    assert analysis["final_gravity"] == 1.010
    assert analysis["abv_percent"] == 5.51
    assert analysis["fermentation"]["status"] == "complete"


def test_status_filter(store: BatchStore):
    one = store.create_batch(name="One", brew_date="2026-11-01", batch_size=19)
    two = store.create_batch(name="Two", brew_date="2026-11-02", batch_size=19)
    store.log_bottling(batch_id=two["id"], bottling_date="2026-11-20")
    assert [item["id"] for item in store.list("active")] == [one["id"]]
    assert [item["id"] for item in store.list("bottled")] == [two["id"]]
    assert store.list("archived") == []


def test_export_includes_every_batch(store: BatchStore, tmp_path: Path):
    store.create_batch(name="One", brew_date="2026-11-01", batch_size=19)
    store.create_batch(name="Two", brew_date="2026-11-02", batch_size=19)
    target = tmp_path / "backup" / "batches.json"
    result = store.export(target)
    export = json.loads(target.read_text(encoding="utf-8"))
    assert result["batch_count"] == 2
    assert export["batch_count"] == 2
    assert len(export["batches"]) == 2
    assert export["schema_version"] == 1
    assert result["bytes"] == target.stat().st_size


def test_export_defaults_inside_data_dir(store: BatchStore):
    store.create_batch(name="One", brew_date="2026-11-01", batch_size=19)
    result = store.export()
    path = Path(result["path"])
    assert path.exists()
    assert store.data_dir in path.parents


def test_export_requires_json_suffix(store: BatchStore):
    with pytest.raises(ValidationError, match="end with .json"):
        store.export("backup.txt")


def test_invalid_batch_id_is_rejected(store: BatchStore):
    with pytest.raises(ValidationError):
        store.get("../../etc/passwd")
    with pytest.raises(ValidationError):
        store.add_ingredient(
            batch_id="nope",
            name="Hop",
            kind="hop",
            amount=1,
            unit="oz",
        )


def test_missing_batch_raises_not_found(store: BatchStore):
    with pytest.raises(NotFoundError):
        store.get("b-0000000000")


def test_validation_errors_are_clear(store: BatchStore):
    with pytest.raises(ValidationError, match="name"):
        store.create_batch(name=" ", brew_date="2026-11-01", batch_size=19)
    batch = store.create_batch(name="One", brew_date="2026-11-01", batch_size=19)
    with pytest.raises(ValidationError, match="kind"):
        store.add_ingredient(
            batch_id=batch["id"], name="Mystery", kind="sparkles", amount=1, unit="g"
        )
    with pytest.raises(ValidationError, match="between"):
        store.add_gravity_reading(batch_id=batch["id"], date="2026-11-01", specific_gravity=9.9)
