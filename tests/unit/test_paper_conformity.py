import pytest

from experiments.conformity import (
    MUTATION_CLASSES,
    PARSERS,
    check_route,
    mutation_block,
    negative_cases,
    reference_vector,
)
from sigma import Context, Digest, Suite

SEED = bytes(range(32))


@pytest.mark.parametrize("suite", tuple(Suite))
def test_reference_and_six_source_routes_share_one_vector(suite):
    vector = reference_vector(SEED, suite, 73, 1)
    assert vector == reference_vector(SEED, suite, 73, 1)
    context = Context.from_bytes(bytes.fromhex(vector["context_hex"]))
    assert context.branch_count == 4
    assert context.challenge == b""
    assert context.application_context == b"Sigma paper study"
    assert Digest.from_bytes(bytes.fromhex(vector["digest_hex"])).context == context
    for route in (
        "bytes",
        "file",
        "reader-4096",
        "reader-65536",
        "incremental-4096",
        "incremental-1048576",
        "incremental-1",
    ):
        assert check_route(vector, route)["equal"]


@pytest.mark.parametrize("route", ("thread-2", "thread-4", "process-2", "process-4"))
def test_parallel_routes_use_same_registered_vector(route):
    vector = reference_vector(SEED, Suite.DEEP_VECTOR, 1, 0)
    assert check_route(vector, route)["equal"]


@pytest.mark.parametrize("suite", tuple(Suite))
def test_all_sixteen_negative_contracts_are_satisfied(suite):
    result = negative_cases(SEED, suite)
    assert result["status"] == "completed"
    assert len(result["cases"]) == 16
    assert len({row["case"] for row in result["cases"]}) == 16
    assert all(row["satisfied"] for row in result["cases"])
    assert sum(row["contract"] == "structural-rejection" for row in result["cases"]) == 12


@pytest.mark.parametrize("parser", tuple(PARSERS))
def test_each_parser_mutation_class_has_precise_acceptance_contract(parser):
    # Small development fixtures; the acquired design uses 256 trials in each cell.
    for mutation in MUTATION_CLASSES:
        result = mutation_block(SEED, parser, mutation, mutations=3)
        assert result["status"] == "completed"
        assert len(result["trials"]) == 3
        assert all(row["satisfied"] for row in result["trials"])


def test_recipe_tampering_is_rejected_and_context_fields_are_strict():
    vector = reference_vector(SEED, Suite.WIDE, 1, 0)
    broken = {**vector, "message_sha256": "0" * 64}
    with pytest.raises(ValueError, match="recipe"):
        check_route(broken, "bytes")
    with pytest.raises(ValueError, match="route"):
        check_route(vector, "other")
    with pytest.raises(ValueError, match="index"):
        reference_vector(SEED, Suite.WIDE, 1, 2)
