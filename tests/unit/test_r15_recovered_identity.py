"""Regressions from preserved, published R15 acquisition artifacts."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable

import pytest

from experiments.common import canonical_json
from experiments.r15_data import RunKeyV3, receipt_path_v3, record_path_v3
from experiments.r15_final_closure import _construct_record
from experiments.r15_wave2_dataset import _load_record as load_wave2
from experiments.r15_wave3a_dataset import _load_record as load_wave3a

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "r15_recovered_identity"
LOADERS = [("branch05", load_wave2), ("red02", load_wave3a)]


def _copy_pair(root: Path, label: str) -> tuple[Path, Path, dict[str, Any]]:
    data = (FIXTURES / f"{label}-raw.json").read_bytes()
    value = json.loads(data)
    key = RunKeyV3(value["freeze_id"], value["attack_id"], value["cell_id"], value["replicate_id"])
    raw, receipt = record_path_v3(root, key), receipt_path_v3(root, key)
    raw.parent.mkdir(parents=True)
    receipt.parent.mkdir(parents=True)
    raw.write_bytes(data)
    receipt.write_bytes((FIXTURES / f"{label}-receipt.json").read_bytes())
    provenance = next(
        item
        for item in json.loads((FIXTURES / "provenance.json").read_text())
        if item["fixture"] == label
    )
    assert hashlib.sha256(data).hexdigest() == provenance["byte_sha256"]
    return raw, receipt, value


@pytest.mark.parametrize("label,loader", LOADERS)
def test_original_record_without_run_key_matches_canonical_receipt(
    tmp_path: Path, label: str, loader: Callable[[Path], tuple[dict[str, Any], str]]
) -> None:
    raw, receipt, value = _copy_pair(tmp_path, label)
    original = raw.read_bytes(), receipt.read_bytes()
    assert "run_key" not in value
    record = _construct_record(value)
    key = RunKeyV3(record.freeze_id, record.attack_id, record.cell_id, record.replicate_id)
    assert loader(raw) == (value, key.stable_id)
    assert json.loads(receipt.read_text())["run_key"] == key.stable_id
    assert (raw.read_bytes(), receipt.read_bytes()) == original


@pytest.mark.parametrize("label,loader", LOADERS)
def test_recovered_record_byte_tampering_is_rejected(
    tmp_path: Path, label: str, loader: Callable[[Path], tuple[dict[str, Any], str]]
) -> None:
    raw, _receipt, _value = _copy_pair(tmp_path, label)
    raw.write_bytes(raw.read_bytes() + b" ")
    with pytest.raises(ValueError, match="receipt digest mismatch"):
        loader(raw)


@pytest.mark.parametrize("label,loader", LOADERS)
def test_recovered_receipt_wrong_run_key_is_rejected(
    tmp_path: Path, label: str, loader: Callable[[Path], tuple[dict[str, Any], str]]
) -> None:
    raw, receipt, _value = _copy_pair(tmp_path, label)
    value = json.loads(receipt.read_text())
    value["run_key"] = value["run_key"].rsplit(":", 1)[0] + ":00000001"
    receipt.write_bytes(canonical_json(value) + b"\n")
    with pytest.raises(ValueError, match="receipt RunKey mismatch"):
        loader(raw)


@pytest.mark.parametrize("label,loader", LOADERS)
@pytest.mark.parametrize("corruption", ["seed", "internal_hash"])
def test_valid_receipt_does_not_replace_record_seed_and_internal_hash_validation(
    tmp_path: Path,
    label: str,
    loader: Callable[[Path], tuple[dict[str, Any], str]],
    corruption: str,
) -> None:
    raw, receipt, value = _copy_pair(tmp_path, label)
    if corruption == "seed":
        value["seed_hex"] = "0" * 64
        payload = {key: item for key, item in value.items() if key != "record_sha256"}
        value["record_sha256"] = hashlib.sha256(canonical_json(payload)).hexdigest()
        expected = "record seed differs from frozen derivation"
    else:
        value["record_sha256"] = "0" * 64
        expected = "record integrity hash mismatch"
    data = canonical_json(value) + b"\n"
    raw.write_bytes(data)
    receipt_value = json.loads(receipt.read_text())
    receipt_value["record_sha256"] = hashlib.sha256(data).hexdigest()
    receipt.write_bytes(canonical_json(receipt_value) + b"\n")
    loaded, _key = loader(raw)
    with pytest.raises(ValueError, match=expected):
        _construct_record(loaded)
