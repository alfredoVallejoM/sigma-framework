"""Synthetic freeze/resume and typed-storage fixtures; no scientific execution."""

from __future__ import annotations

import copy
import hashlib
import json
from array import array
from pathlib import Path
from typing import Any

import pytest

from experiments import runner
from experiments.seeds import canonical_json


@pytest.fixture
def frozen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    sources = {"synthetic-source.py": "11" * 32, "synthetic-lock.txt": "22" * 32}
    monkeypatch.setattr(runner, "source_manifest", lambda: dict(sources))
    monkeypatch.setattr(runner, "observed_environment", lambda: {"fixture": "stable environment"})
    # These are frozen synthetic inputs, not evidence that a pilot ran.
    pilot = runner.freeze_manifest(tmp_path, "pilot", master=b"\x55" * 32)
    (tmp_path / "active-pilot.json").write_text(
        json.dumps({"manifest": str(Path(pilot["directory"]) / "manifest.json")})
    )
    for name in ("pilot-projection.json", "calibration.json"):
        (tmp_path / name).write_text('{"fixture":"synthetic, no acquisition"}')
    manifest = runner.freeze_manifest(tmp_path, "confirmatory", master=bytes(range(32)))
    path = Path(manifest["directory"]) / "manifest.json"
    return manifest, path, sources


def _rewritten(path: Path, changed: dict[str, Any]) -> Path:
    """Recompute the outer hash: rejection must come from semantic consistency."""
    data = canonical_json(changed)
    target = path.parent.parent / hashlib.sha256(data).hexdigest() / "manifest.json"
    target.parent.mkdir()
    target.write_bytes(data)
    return target


def test_frozen_manifest_round_trip_is_exact_and_resume_does_not_overwrite(frozen) -> None:
    manifest, path, _sources = frozen
    before = path.read_bytes(), path.stat().st_ino, path.stat().st_mtime_ns
    assert manifest["plan_hash"] == runner.FROZEN_PLAN_HASH
    assert len(manifest["blocks"]) == 4153
    assert runner.load_manifest(path) == manifest
    assert (
        runner.freeze_manifest(path.parents[2], "confirmatory", master=bytes(range(32))) == manifest
    )
    assert (path.read_bytes(), path.stat().st_ino, path.stat().st_mtime_ns) == before


@pytest.mark.parametrize(
    "mutation",
    (
        "phase",
        "invalid-phase",
        "plan-hash",
        "source-hash",
        "master",
        "short-master",
        "block-seed",
        "input-seed",
        "block-id",
        "missing-block",
        "dispatch-order",
    ),
)
def test_semantically_changed_manifest_is_rejected_even_with_recomputed_hash(
    frozen, mutation: str
) -> None:
    _manifest, path, _sources = frozen
    changed = copy.deepcopy(json.loads(path.read_bytes()))
    if mutation == "phase":
        changed["phase"] = "pilot"
    elif mutation == "invalid-phase":
        changed["phase"] = "unlabelled"
    elif mutation == "plan-hash":
        changed["plan_hash"] = "33" * 32
    elif mutation == "source-hash":
        changed["source_hash"] = "33" * 32
    elif mutation == "master":
        changed["master_seed_hex"] = "33" * 32
    elif mutation == "short-master":
        changed["master_seed_hex"] = "33"
    elif mutation == "block-seed":
        changed["blocks"][0]["block_seed_hex"] = "33" * 32
    elif mutation == "input-seed":
        changed["blocks"][0]["input_seed_hex"] = "33" * 32
    elif mutation == "block-id":
        changed["blocks"][0]["block_id"] = "33" * 32
    elif mutation == "missing-block":
        changed["blocks"].pop()
    else:
        changed["dispatch_order"][0], changed["dispatch_order"][1] = (
            changed["dispatch_order"][1],
            changed["dispatch_order"][0],
        )
    with pytest.raises(ValueError):
        runner.load_manifest(_rewritten(path, changed))


def test_changed_executable_or_lock_source_invalidates_resume(frozen) -> None:
    _manifest, path, sources = frozen
    sources["synthetic-lock.txt"] = "44" * 32
    with pytest.raises(ValueError, match="source changed after freeze"):
        runner.load_manifest(path)


def test_changed_observed_environment_invalidates_resume(
    frozen, monkeypatch: pytest.MonkeyPatch
) -> None:
    _manifest, path, _sources = frozen
    monkeypatch.setattr(
        runner, "observed_environment", lambda: {"fixture": "different environment"}
    )
    with pytest.raises(ValueError, match="environment differs"):
        runner.load_manifest(path)


def test_changed_pilot_calibration_dependency_invalidates_resume(frozen) -> None:
    _manifest, path, _sources = frozen
    (path.parents[2] / "calibration.json").write_text('{"fixture":"changed calibration"}')
    with pytest.raises(ValueError, match="pilot/calibration dependencies changed"):
        runner.load_manifest(path)


@pytest.mark.parametrize("mutation", ("changed", "absent"))
def test_pilot_manifest_contents_are_verified_as_a_confirmatory_dependency(
    frozen, mutation: str
) -> None:
    _manifest, path, _sources = frozen
    root = path.parents[2]
    pilot = Path(json.loads((root / "active-pilot.json").read_bytes())["manifest"])
    before = path.read_bytes()
    if mutation == "changed":
        altered = json.loads(pilot.read_bytes())
        altered["master_seed_hex"] = "66" * 32
        pilot.write_bytes(canonical_json(altered))
    else:
        pilot.unlink()
    with pytest.raises((OSError, ValueError)):
        runner.load_manifest(path)
    assert path.read_bytes() == before
    assert not (root / "resource-ledger.json").exists()


@pytest.mark.parametrize("phase", ("pilot", "confirmatory"))
def test_active_pointer_rejects_valid_manifest_from_the_other_phase(
    frozen, monkeypatch: pytest.MonkeyPatch, phase: str
) -> None:
    _manifest, confirmatory, _sources = frozen
    root = confirmatory.parents[2]
    pilot = Path(json.loads((root / "active-pilot.json").read_bytes())["manifest"])
    swapped = confirmatory if phase == "pilot" else pilot
    (root / f"active-{phase}.json").write_bytes(canonical_json({"manifest": str(swapped)}))
    before = swapped.read_bytes()
    monkeypatch.setattr(
        runner, "freeze_manifest", lambda *a, **k: pytest.fail("replaced frozen study seeds")
    )
    with pytest.raises(ValueError, match="phase differs from its pointer"):
        runner._active_manifest(root, phase)
    assert swapped.read_bytes() == before
    assert not (root / "resource-ledger.json").exists()


@pytest.mark.parametrize(
    "kind", ("absolute-escape", "parent-escape", "file-symlink", "parent-symlink")
)
def test_active_pointer_rejects_workspace_escape_and_symlinks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    root = tmp_path / "workspace"
    root.mkdir()
    original = root / "pilot" / "original" / "manifest.json"
    original.parent.mkdir(parents=True)
    original.write_bytes(b"inert route fixture, never parsed")
    if kind == "absolute-escape":
        target = tmp_path / "outside" / "manifest.json"
    elif kind == "parent-escape":
        target = root / ".." / "outside" / "manifest.json"
    elif kind == "file-symlink":
        target = root / "alias.json"
        target.symlink_to(original)
    else:
        alias = root / "alias"
        alias.symlink_to(original.parent, target_is_directory=True)
        target = alias / "manifest.json"
    (root / "active-pilot.json").write_bytes(canonical_json({"manifest": str(target)}))
    monkeypatch.setattr(
        runner, "load_manifest", lambda *a, **k: pytest.fail("loaded an invalid pointer target")
    )
    with pytest.raises(ValueError, match="escapes resource workspace or uses symlinks"):
        runner._active_manifest(root, "pilot")
    assert original.read_bytes() == b"inert route fixture, never parsed"


def test_noncanonical_or_changed_existing_manifest_is_never_overwritten(frozen) -> None:
    _manifest, path, _sources = frozen
    changed = json.dumps(json.loads(path.read_bytes()), indent=2).encode()
    path.write_bytes(changed)
    with pytest.raises(ValueError, match="integrity or identity"):
        runner.load_manifest(path)
    with pytest.raises(ValueError, match="frozen manifest changed"):
        runner.freeze_manifest(path.parents[2], "confirmatory", master=bytes(range(32)))
    assert path.read_bytes() == changed


def test_typed_array_has_known_big_endian_bytes_and_round_trips(tmp_path: Path) -> None:
    encoded = runner.encode_payload(array("H", [0x0102, 0x0304]), tmp_path)
    assert encoded == {
        "$array": {"$bytes": "01020304"},
        "typecode": "H",
        "shape": [2],
        "itemsize": 2,
        "byteorder": "big",
    }
    assert runner.decode_payload(encoded, tmp_path) == array("H", [0x0102, 0x0304])


@pytest.mark.parametrize("shape", ([], [1], [2, 999], [2, 0]))
def test_typed_array_rejects_malformed_shape(tmp_path: Path, shape: list[int]) -> None:
    encoded = {
        "$array": {"$bytes": "01020304"},
        "typecode": "H",
        "shape": shape,
        "itemsize": 2,
        "byteorder": "big",
    }
    with pytest.raises(ValueError, match="array metadata mismatch"):
        runner.decode_payload(encoded, tmp_path)
