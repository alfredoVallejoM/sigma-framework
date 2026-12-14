import json
from array import array
from collections import Counter
from pathlib import Path

import pytest

from experiments.runner import (
    FROZEN_PLAN_HASH,
    Block,
    block_seed,
    expand_plan,
    input_seed,
    load_block,
    load_plan,
    plan_hash,
    save_block,
)


def test_frozen_expansion_and_independent_run_keys() -> None:
    plan = load_plan()
    blocks = expand_plan(plan)
    assert plan_hash(plan) == FROZEN_PLAN_HASH
    assert len({b.key(FROZEN_PLAN_HASH) for b in blocks}) == len(blocks) == 4153
    assert Counter(b.battery for b in blocks) == {
        "C": 153,
        "T": 80,
        "W": 40,
        "D": 780,
        "A": 400,
        "P": 2700,
    }
    counts = Counter(b.parameters["section"] for b in blocks)
    for row in plan["batteries"]["P"]["matrix"]:
        assert counts[row["id"]] == row["planned"]
    assert counts["D1-D2"] * 5 == plan["counts"]["D"]["D1_pairs"]


def test_paired_inputs_have_distinct_observation_seeds() -> None:
    blocks = expand_plan(load_plan())
    paired = [
        b for b in blocks if b.battery == "P" and b.block == 0 and b.parameters["size"] == 128
    ]
    master = bytes(range(32))
    assert len({input_seed(master, "confirmatory", b) for b in paired}) == 1
    assert len({block_seed(master, "confirmatory", b) for b in paired}) == len(paired)
    assert input_seed(master, "pilot", paired[0]) != input_seed(master, "confirmatory", paired[0])


def test_atomic_blocks_round_trip_arrays_reject_tampering_and_do_not_repeat(tmp_path: Path) -> None:
    block = Block("W", "shared", 0, {})
    values = array("H", range(4096))
    result = {"status": "no-match", "values": values, "shared": values, "context": bytes(32)}
    directory = save_block(tmp_path, block, FROZEN_PLAN_HASH, "frozen-source", result)
    restored = load_block(directory, block, FROZEN_PLAN_HASH, "frozen-source")
    assert restored["data"]["values"] == values
    assert len(list(directory.glob("*.bin"))) == 1
    assert restored["status"] == "no-match"
    save_block(
        tmp_path, block, FROZEN_PLAN_HASH, "frozen-source", {"status": "completed", "values": [0]}
    )
    assert load_block(directory, block, FROZEN_PLAN_HASH, "frozen-source") == restored
    with pytest.raises(ValueError, match="identity"):
        load_block(directory, block, FROZEN_PLAN_HASH, "wrong-source")
    blob = next(directory.glob("*.bin"))
    blob.write_bytes(b"changed")
    with pytest.raises(ValueError, match="integrity"):
        load_block(directory, block, FROZEN_PLAN_HASH, "frozen-source")


def test_record_identity_is_checked_even_if_receipt_hash_was_replaced(tmp_path: Path) -> None:
    import hashlib

    block = Block("T", "T1", 0, {})
    directory = save_block(tmp_path, block, FROZEN_PLAN_HASH, "source", {"status": "completed"})
    record_path = directory / "record.json"
    record = json.loads(record_path.read_text())
    record["run_key"][-1] = 1
    record_path.write_text(json.dumps(record))
    receipt_path = directory / "receipt.json"
    receipt = json.loads(receipt_path.read_text())
    receipt["files"]["record.json"] = {
        "sha256": hashlib.sha256(record_path.read_bytes()).hexdigest(),
        "bytes": record_path.stat().st_size,
    }
    receipt_path.write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match="identity"):
        load_block(directory, block, FROZEN_PLAN_HASH, "source")
